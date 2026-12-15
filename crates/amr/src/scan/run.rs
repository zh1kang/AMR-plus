//! The run of one scan: each stage in order, each writing its artifact
//! before the next starts, and the report or failure record at the end.

use std::collections::BTreeSet;
use std::path::Path;
use std::time::Instant;

use crate::artifact::ArtifactStore;
use crate::artifact::report::{
    Coverage, Execution, ExecutionStatus, FailureRecord, IncompleteCause, ReducerStatus,
    ScanReport, Spend,
};
use crate::digest::sha256_hex;
use crate::error::{InventoryError, ResumeError, ScanError, SnapshotError};
use crate::finding::Finding;
use crate::finding::order::{assign_ids, dedup_findings, merge_stages, prioritize};
use crate::provider::ledger::BudgetRecord;
use crate::scan::config::{PlanSource, RunIdentity, ScanSettings, planner_protocol};
use crate::scan::parent::{ParentRun, ResumeIdentity};
use crate::stage::batch::{Batch, bounded_batches};
use crate::stage::inventory::{self, FileStatus, Inventory};
use crate::stage::map::{MapInput, run_map};
use crate::stage::plan::{Preambles, SavedPlan, validate_task};
use crate::stage::planner::{PlannerInput, generate_plan};
use crate::stage::reduce::{ReduceInput, Reduction, run_reduce};
use crate::stage::refine::ledger::{Ledger, LedgerInput};
use crate::stage::refine::run::{RefineInput, run_refinement};
use crate::worker::Worker;

/// The run's provider usage, read once the scan ends.
pub type BudgetSource<'a> = &'a (dyn Fn() -> BudgetRecord + Sync);

/// Run one scan: create the attempt directory, write `config.json`, run the
/// stages, then write `budget.json` and `report.json` or `failure.json`.
///
/// # Errors
/// The attempt directory could not be created, a stage failed, or an
/// artifact could not be written. A stage failure is also recorded in
/// `failure.json`.
pub async fn run_scan(
    settings: &ScanSettings,
    worker: &dyn Worker,
    budget: Option<BudgetSource<'_>>,
) -> Result<ScanReport, ScanError> {
    let store = ArtifactStore::create(&settings.artifacts, &settings.root)?;
    let identity = RunIdentity::new(settings, planner_protocol(&settings.plan));
    store.write_json("config.json", &identity)?;
    let mut result = Pipeline {
        settings,
        worker,
        store: &store,
        identity: &identity,
        started: Instant::now(),
        spend: Spend::default(),
    }
    .run()
    .await;
    if let Some(budget) = budget {
        let record = budget();
        store.write_json("budget.json", &record)?;
        if let Ok(report) = &mut result
            && let Some(execution) = &mut report.execution
        {
            execution.estimated_cost_usd = record.usage.estimated_cost_usd();
            if record.exceeded() {
                execution.mark_incomplete(IncompleteCause::BudgetExceeded);
            }
        }
    }
    match &result {
        Ok(report) => store.write_json("report.json", report)?,
        Err(error) => store.write_json(
            "failure.json",
            &FailureRecord {
                error: error.to_string(),
                mode: identity.mode.clone(),
                outcome: error.outcome(),
                status: "failed".into(),
            },
        )?,
    }
    result
}

struct Pipeline<'a> {
    settings: &'a ScanSettings,
    worker: &'a dyn Worker,
    store: &'a ArtifactStore,
    identity: &'a RunIdentity,
    started: Instant,
    spend: Spend,
}

/// The selection pass and what the plan made of the snapshot.
struct Selection {
    plan: SavedPlan,
    plan_sha256: String,
    inventory: Inventory,
    batches: Vec<Batch>,
}

impl Pipeline<'_> {
    async fn run(mut self) -> Result<ScanReport, ScanError> {
        let selection = self.select().await?;
        let mut execution = Execution {
            mode: self.identity.mode.clone(),
            status: ExecutionStatus::Complete,
            plan_sha256: selection.plan_sha256.clone(),
            reducer: ReducerStatus::Skipped,
            snapshot_unchanged: true,
            estimated_cost_usd: None,
            predicted_files: Vec::new(),
            coverage: Coverage::default(),
            incomplete_causes: BTreeSet::new(),
        };
        let (parent, resume_count) = self.resume(&selection)?;
        self.store.write_json("shards.json", &selection.batches)?;
        let refine = self.settings.refine();
        if refine.is_some_and(|refine| refine.preview) && resume_count != selection.batches.len() {
            return Err(ResumeError::PreviewIncomplete.into());
        }

        let root = self.settings.root.as_path();
        let preambles = Preambles::for_task(&selection.plan.task);
        let map = run_map(
            self.worker,
            self.store,
            &MapInput {
                root,
                preamble: &preambles.investigate,
                batches: &selection.batches,
                model: &self.settings.map_model,
                turns: self.settings.map_turns,
                wrap_up: self.settings.map_wrap_up,
                concurrency: self.settings.max_concurrency,
                parent: parent.as_ref().map(|parent| (parent, resume_count)),
                refine: refine.is_some(),
            },
        )
        .await?;
        self.spend.absorb(map.spend);
        let mut coverage = Coverage {
            eligible_files: selection.inventory.counts.eligible_files,
            in_scope_files: selection.inventory.counts.in_scope_files,
            signal_files: selection.inventory.counts.signal_files,
            queued_shards: selection.batches.len(),
            dispatched_shards: map.dispatched,
            unresolved_shards: map.unresolved.len(),
            ..Coverage::default()
        };
        let mut files_read = map.files_read.clone();
        let mut findings = map.findings.clone();

        if let Some(config) = refine {
            let outcome = self
                .refine(config, &selection, &map, parent.as_ref())
                .await?;
            if config.preview {
                execution.status = ExecutionStatus::Planned;
                execution.coverage.queued_shards = coverage.queued_shards;
                execution.coverage.dispatched_shards = coverage.dispatched_shards;
                return Ok(self.report(&selection, 0, Vec::new(), execution));
            }
            self.spend.absorb(outcome.spend);
            files_read.extend(outcome.files_read);
            coverage.refine_failed_workers = outcome.failed;
            if !outcome.findings.is_empty() {
                findings = merge_stages(outcome.findings, findings);
            }
        }

        let mut candidates = dedup_findings(findings);
        for (index, finding) in candidates.iter_mut().enumerate() {
            finding.id = format!("f-{index:04}");
        }
        self.store.write_json("map-findings.json", &candidates)?;

        let mut worker_failures = map.unresolved.len();
        let reduction = self
            .reduce(
                &preambles.reduce,
                &candidates,
                parent.as_ref(),
                worker_failures,
            )
            .await?;
        worker_failures += reduction.fallback_groups;
        if !candidates.is_empty() {
            execution.reducer = if reduction.fallback_groups == 0 {
                ReducerStatus::Complete
            } else {
                ReducerStatus::Incomplete
            };
        }
        coverage.reducer_fallback_groups = reduction.fallback_groups;
        coverage.reducer_fallback_findings = reduction.fallback_findings;
        let mut reported = reduction.findings;
        assign_ids(&mut reported);
        prioritize(&mut reported);

        coverage.files_read = files_read.len();
        execution.coverage = coverage;
        self.complete(&selection, &reported, &mut execution);
        Ok(self.report(&selection, worker_failures, reported, execution))
    }

    /// The parent attempt of a resume and how many of its shards are
    /// reusable.
    fn resume(&self, selection: &Selection) -> Result<(Option<ParentRun>, usize), ScanError> {
        let Some(dir) = &self.settings.resume_from else {
            return Ok((None, 0));
        };
        let parent = ParentRun::read(dir)?;
        let count = parent.resume_count(
            &ResumeIdentity::from_config(&to_value(self.identity)?)?,
            &selection.plan_sha256,
            &selection.batches,
        )?;
        Ok((Some(parent), count))
    }

    /// The refinement after Map.
    async fn refine(
        &self,
        config: &crate::stage::refine::RefineConfig,
        selection: &Selection,
        map: &crate::stage::map::MapOutput,
        parent: Option<&ParentRun>,
    ) -> Result<crate::stage::refine::run::RefineOutcome, ScanError> {
        let eligible: BTreeSet<String> = selection
            .inventory
            .eligible()
            .map(|path| path.to_string_lossy().replace('\\', "/"))
            .collect();
        let unresolved = selection
            .batches
            .iter()
            .filter(|batch| map.unresolved.contains(&batch.id))
            .map(|batch| (batch.id.clone(), batch.files()))
            .collect();
        let ledger = Ledger::build(&LedgerInput {
            eligible: selection.inventory.eligible().collect(),
            files_read: &map.files_read,
            unresolved,
            findings: &map.findings,
        });
        run_refinement(
            self.worker,
            self.store,
            &RefineInput {
                config,
                root: &self.settings.root,
                task: &selection.plan.task,
                ledger: &ledger,
                eligible: &eligible,
                batches: &selection.batches,
                map_model: &self.settings.map_model,
                map_turns: self.settings.map_turns,
                planner_turns: self.settings.planner_turns,
                concurrency: self.settings.max_concurrency,
                parent,
            },
        )
        .await
    }

    /// Reduce the candidates, reusing the parent's reducer records when it
    /// reduced the same candidates with the same reducer and Map had no
    /// failure.
    async fn reduce(
        &mut self,
        preamble: &str,
        candidates: &[Finding],
        parent: Option<&ParentRun>,
        map_failures: usize,
    ) -> Result<Reduction, ScanError> {
        if candidates.is_empty() {
            return Ok(Reduction::default());
        }
        let protocol = self.settings.reducer.protocol();
        let reuse_from = match parent {
            Some(parent)
                if map_failures == 0 && parent.same_reducer_inputs(protocol, candidates)? =>
            {
                Some(parent)
            }
            _ => None,
        };
        let reduction = run_reduce(
            self.worker,
            self.store,
            &ReduceInput {
                reducer: self.settings.reducer,
                preamble,
                model: &self.settings.reduce_model,
                turns: self.settings.reduce_turns,
                concurrency: self.settings.max_concurrency,
                reuse_from,
            },
            candidates,
        )
        .await?;
        self.spend.absorb(reduction.spend);
        Ok(reduction)
    }

    /// Check the snapshot again and set the completion status, causes and
    /// predicted files.
    fn complete(&self, selection: &Selection, reported: &[Finding], execution: &mut Execution) {
        let root = self.settings.root.as_path();
        let after = inventory::scan(root, &[]);
        let snapshot_unchanged =
            after.is_ok_and(|after| after.snapshot == selection.plan.snapshot_sha256);
        for (failed, cause) in [
            (
                execution.coverage.unresolved_shards > 0,
                IncompleteCause::UnresolvedShards,
            ),
            (
                execution.coverage.refine_failed_workers > 0,
                IncompleteCause::RefineFailed,
            ),
            (
                execution.coverage.reducer_fallback_groups > 0,
                IncompleteCause::ReducerFallback,
            ),
            (
                selection.inventory.is_incomplete(),
                IncompleteCause::InventoryIncomplete,
            ),
            (!snapshot_unchanged, IncompleteCause::SnapshotChanged),
        ] {
            if failed {
                execution.mark_incomplete(cause);
            }
        }
        if execution.status == ExecutionStatus::Complete && selection.batches.is_empty() {
            execution.status = ExecutionStatus::NoDispatch;
        }
        execution.snapshot_unchanged = snapshot_unchanged;
        execution.predicted_files = reported
            .iter()
            .map(|finding| finding.file.clone())
            .collect::<BTreeSet<_>>()
            .into_iter()
            .collect();
    }

    /// Inventory, plan and selection: `files.json`, the plan records,
    /// `plan.json`.
    async fn select(&mut self) -> Result<Selection, ScanError> {
        let root = self.settings.root.as_path();
        let inventory = inventory::scan(root, &[])?;
        if inventory.is_incomplete() {
            self.store.write_json("files.json", &inventory.files)?;
            return Err(InventoryError::Unreadable.into());
        }
        let plan = match &self.settings.plan {
            PlanSource::Generate { task } => {
                validate_task(task)?;
                let paths = inventory
                    .files
                    .iter()
                    .filter(|file| file.status == FileStatus::NoMatch)
                    .map(|file| file.path.clone())
                    .collect();
                let (decomposition, spend) = generate_plan(
                    self.worker,
                    self.store,
                    PlannerInput {
                        task,
                        root,
                        paths,
                        model: &self.settings.planner_model,
                        turns: self.settings.planner_turns,
                    },
                )
                .await?;
                self.spend = spend;
                SavedPlan::new(
                    task,
                    &inventory.snapshot,
                    &self.settings.planner_model,
                    decomposition,
                )
            }
            PlanSource::Saved(path) => SavedPlan::read(path)?,
        };
        let selectors = plan.validate(&inventory.snapshot)?;
        let bytes = plan.to_bytes();
        self.store.write_bytes("plan.json", &bytes)?;
        let plan_sha256 = sha256_hex(&bytes);
        let selected = inventory::scan(root, &selectors)?;
        self.store.write_json("files.json", &selected.files)?;
        if selected.snapshot != inventory.snapshot {
            return Err(SnapshotError::ChangedAfterPlanning.into());
        }
        let batches = bounded_batches(&selected.signals, self.settings.batch_size);
        Ok(Selection {
            plan,
            plan_sha256,
            inventory: selected,
            batches,
        })
    }

    fn report(
        &self,
        selection: &Selection,
        worker_failures: usize,
        findings: Vec<Finding>,
        execution: Execution,
    ) -> ScanReport {
        ScanReport {
            profile: "agentic".into(),
            repo_root: self.settings.root.to_string_lossy().into_owned(),
            scanned_files: selection.inventory.counts.signal_files,
            dropped_files: selection.inventory.counts.dropped_files,
            signals: selection.inventory.signals.len(),
            shards: selection.batches.len(),
            worker_failures,
            findings,
            chains: Vec::new(),
            cost_usd: self.spend.cost_usd,
            tokens: self.spend.tokens,
            duration_ms: self.started.elapsed().as_millis(),
            incremental: false,
            base_commit: None,
            execution: Some(execution),
        }
    }
}

fn to_value(identity: &RunIdentity) -> Result<serde_json::Value, ScanError> {
    serde_json::to_value(identity).map_err(|source| {
        crate::error::ArtifactError::Json {
            path: Path::new("config.json").to_path_buf(),
            source,
        }
        .into()
    })
}
