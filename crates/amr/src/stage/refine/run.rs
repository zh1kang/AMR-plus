//! The refinement runner: the planner's questions and one worker per
//! question, within a dollar cap shared across attempts.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use futures::StreamExt;
use serde::{Deserialize, Serialize};

use super::ledger::{Ledger, LedgerRecord};
use super::{
    Investigation, PLANNER_WRAP_UP_PROMPT, Prices, REFINE_PROTOCOL, RefineConfig, parse_plan,
    planner_key, planner_prompt, planner_prompt_without_ledger, priced, worker_key, worker_prompt,
};
use crate::artifact::ArtifactStore;
use crate::artifact::record::{
    RecordStatus, Verdict, WorkerFailure, WorkerOutcome, WorkerRecord, WorkerResult, run_of,
};
use crate::artifact::report::Spend;
use crate::error::ScanError;
use crate::finding::Finding;
use crate::finding::judge::{judge, read_paths};
use crate::finding::order::sort_findings;
use crate::scan::parent::ParentRun;
use crate::stage::batch::Batch;
use crate::worker::Worker;
use crate::worker::meter::SpendMeter;
use crate::worker::run::WorkerProfile;

/// Planner attempts; the second gets the first's validation error.
const PLANNER_ATTEMPTS: usize = 2;
/// Characters of a rejected answer quoted in the retry prompt.
const REJECTED_QUOTE_CHARS: usize = 6_000;

/// How the refinement planner ended.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PlannerStatus {
    /// A valid plan.
    Accepted,
    /// No valid plan after every attempt.
    Invalid,
    /// The cap was reached before the planner started.
    Budget,
    /// The planner stopped on an infrastructure error.
    Failed,
}

/// What the refinement did, as `refine-summary.json` names it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RefineDisposition {
    /// A valid plan with no question.
    NoQuestions,
    /// Questions were asked.
    Refined,
    /// No valid plan.
    PlannerInvalidZeroQuestions,
    /// The cap was reached before the planner.
    CapReachedBeforePlanner,
    /// The planner failed.
    PlannerFailed,
}

impl RefineDisposition {
    fn of(status: PlannerStatus, questions: usize) -> Self {
        match status {
            PlannerStatus::Accepted if questions == 0 => Self::NoQuestions,
            PlannerStatus::Accepted => Self::Refined,
            PlannerStatus::Invalid => Self::PlannerInvalidZeroQuestions,
            PlannerStatus::Budget => Self::CapReachedBeforePlanner,
            PlannerStatus::Failed => Self::PlannerFailed,
        }
    }
}

/// One worker of `refine-plan.json`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlannedWorker {
    /// Ledger findings in its start files.
    pub already_reported: usize,
    /// [`worker_key`].
    pub key: String,
    /// `refine-NNNN`.
    pub shard_id: String,
}

/// `refine-plan.json`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RefinePlanRecord {
    /// The planner's questions.
    pub investigations: Vec<Investigation>,
    /// [`planner_key`].
    pub planner_key: String,
    /// [`REFINE_PROTOCOL`].
    pub protocol: u32,
    /// The attempt the planner answer was reused from.
    pub reused_from: Option<PathBuf>,
    /// The planner status.
    pub status: PlannerStatus,
    /// The workers.
    pub workers: Vec<PlannedWorker>,
}

#[derive(Serialize)]
struct PreviewRecord {
    approx_planner_prompt_tokens: usize,
    ledger_chars: usize,
    max_questions: usize,
    planner_prompt_chars: usize,
    protocol: u32,
}

#[derive(Serialize)]
struct SpendRecord {
    prior_usd: f64,
}

#[derive(Serialize)]
#[serde(untagged)]
enum PlannerSummary {
    Own {
        attempts: usize,
        cost_usd: f64,
        model: String,
        outside_cap: bool,
        prices_per_million: Option<Prices>,
        reasoning_effort: Option<String>,
        reused: bool,
        status: PlannerStatus,
    },
    Shared {
        attempts: usize,
        reused: bool,
        status: PlannerStatus,
    },
}

#[derive(Serialize)]
#[serde(untagged)]
enum QuestionRow {
    Ran {
        error: Option<String>,
        findings: usize,
        outcome: WorkerOutcome,
        property: String,
        question: String,
        reused: bool,
        shard_id: String,
        start_files: Vec<String>,
        status: RecordStatus,
    },
    Skipped {
        findings: usize,
        outcome: WorkerOutcome,
        question: String,
        shard_id: String,
        status: RecordStatus,
    },
}

#[derive(Serialize)]
struct SummaryRecord {
    asked: usize,
    cap_hit: bool,
    cap_usd: f64,
    cost_usd: f64,
    dispatched: usize,
    disposition: RefineDisposition,
    failed: usize,
    findings: usize,
    over_cap: bool,
    planner: PlannerSummary,
    prices_per_million: Prices,
    prior_usd: f64,
    protocol: u32,
    questions: Vec<QuestionRow>,
    reused: usize,
    skipped: usize,
    spent_usd: f64,
}

/// Settings and first-pass results the refinement starts from.
pub struct RefineInput<'a> {
    /// The refinement settings.
    pub config: &'a RefineConfig,
    /// The canonical scan root.
    pub root: &'a Path,
    /// The task.
    pub task: &'a str,
    /// The first-pass ledger.
    pub ledger: &'a Ledger,
    /// Eligible files, repository-relative with `/`.
    pub eligible: &'a BTreeSet<String>,
    /// The first-pass batches.
    pub batches: &'a [Batch],
    /// Map model, which the workers and a shared planner use.
    pub map_model: &'a str,
    /// Map turns.
    pub map_turns: usize,
    /// Planner turns.
    pub planner_turns: usize,
    /// Workers in flight.
    pub concurrency: usize,
    /// The resumed attempt.
    pub parent: Option<&'a ParentRun>,
}

/// What the refinement produced.
#[derive(Debug, Default)]
pub struct RefineOutcome {
    /// Findings of every worker, sorted.
    pub findings: Vec<Finding>,
    /// What this attempt's planner and workers cost.
    pub spend: Spend,
    /// Files read without an error.
    pub files_read: BTreeSet<String>,
    /// The planner or workers that stopped on an infrastructure error.
    pub failed: usize,
}

/// The 90th-percentile cost of one request among first-pass shard records:
/// each record's cost spread over its turns.
#[must_use]
pub fn request_estimate(records: &[WorkerRecord], prices: Prices) -> f64 {
    let mut costs: Vec<f64> = records
        .iter()
        .map(|record| {
            let turns = record.turns_used.unwrap_or(1).max(1);
            priced(prices, record.tokens().unwrap_or_default()) / turns as f64
        })
        .collect();
    costs.sort_by(f64::total_cmp);
    costs
        .get((costs.len() * 9 / 10).min(costs.len().saturating_sub(1)))
        .copied()
        .unwrap_or(0.0)
}

/// What earlier attempts spent against the cap: the parent's own prior
/// spend plus its refinement workers, and its planner attempts when the
/// planner is in the cap. Reused records were paid by an earlier attempt.
fn prior_spend(parent: &ParentRun, prices: Prices, count_planner: bool) -> Result<f64, ScanError> {
    #[derive(Deserialize)]
    struct Prior {
        prior_usd: Option<f64>,
    }
    let Some(prior) = parent.read_optional::<Prior>("refine-spend.json")? else {
        return Ok(0.0);
    };
    let mut spent = prior.prior_usd.unwrap_or(0.0);
    for name in parent.file_names()? {
        let Some(stem) = name.strip_suffix(".json") else {
            continue;
        };
        let worker = stem
            .strip_prefix("refine-")
            .is_some_and(|rest| !rest.is_empty() && rest.bytes().all(|b| b.is_ascii_digit()));
        if !(worker || (count_planner && stem.starts_with("refine-plan-attempt-"))) {
            continue;
        }
        let Some(record) = parent.record(stem)? else {
            continue;
        };
        if record.reused_from.is_none()
            && let Some(tokens) = record.tokens()
        {
            spent += priced(prices, tokens);
        }
    }
    Ok(spent)
}

fn tokens_of(result: &WorkerResult) -> Option<[u64; 4]> {
    run_of(result).map(|run| {
        [
            run.input_tokens,
            run.cache_read_tokens,
            run.output_tokens,
            run.cache_write_tokens,
        ]
    })
}

struct PlannerResult {
    status: PlannerStatus,
    investigations: Vec<Investigation>,
    attempts: usize,
    reused: bool,
    own_cost: f64,
    planner_cost: f64,
}

/// Ask the planner, then run one worker per question. Writes `ledger.json`,
/// `refine-planner-prompt.txt`, `refine-spend.json`, the planner attempts,
/// `refine-plan.json`, `refine-NNNN.json` and `refine-summary.json`; a
/// preview writes only the first two and `refine-preview.json`.
pub async fn run_refinement(
    worker: &dyn Worker,
    store: &ArtifactStore,
    input: &RefineInput<'_>,
) -> Result<RefineOutcome, ScanError> {
    let config = input.config;
    let ledger_text = input.ledger.render();
    store.write_json(
        "ledger.json",
        &LedgerRecord::new(input.ledger, &ledger_text),
    )?;
    let prompt = if config.no_ledger {
        planner_prompt_without_ledger(input.task, input.root, config.max_questions)
    } else {
        planner_prompt(input.task, input.root, &ledger_text, config.max_questions)
    };
    store.write_bytes("refine-planner-prompt.txt", prompt.as_bytes())?;
    let mut outcome = RefineOutcome::default();
    if config.preview {
        store.write_json(
            "refine-preview.json",
            &PreviewRecord {
                approx_planner_prompt_tokens: prompt.len() / 4,
                ledger_chars: ledger_text.len(),
                max_questions: config.max_questions,
                planner_prompt_chars: prompt.len(),
                protocol: REFINE_PROTOCOL,
            },
        )?;
        return Ok(outcome);
    }

    let planner_in_cap = config.planner_prices.is_none();
    let prior = match input.parent {
        Some(parent) => prior_spend(parent, config.prices, planner_in_cap)?,
        None => 0.0,
    };
    store.write_json("refine-spend.json", &SpendRecord { prior_usd: prior })?;
    let mut first_pass = Vec::with_capacity(input.batches.len());
    for batch in input.batches {
        if let Some(record) = store.read_json::<WorkerRecord>(&format!("{}.json", batch.id))? {
            first_pass.push(record);
        }
    }
    let meter = Arc::new(SpendMeter::new(
        config.budget_usd,
        config.prices,
        prior,
        request_estimate(&first_pass, config.prices),
    ));
    let key = planner_key(&prompt, input.map_model, input.planner_turns, config);
    let previous_plan = match input.parent {
        Some(parent) => parent.read_optional::<RefinePlanRecord>("refine-plan.json")?,
        None => None,
    };

    let planner = match previous_plan.as_ref().filter(|plan| {
        plan.planner_key == key
            && matches!(
                plan.status,
                PlannerStatus::Accepted | PlannerStatus::Invalid
            )
    }) {
        Some(plan) => PlannerResult {
            status: plan.status,
            investigations: plan.investigations.clone(),
            attempts: 0,
            reused: true,
            own_cost: 0.0,
            planner_cost: 0.0,
        },
        None => run_planner(worker, store, input, &prompt, &meter, &mut outcome).await?,
    };

    let parent_dir = input.parent.map(|parent| parent.dir().to_path_buf());
    let (prepared, reusable) = plan_workers(
        store,
        input,
        &planner,
        key,
        previous_plan.as_ref(),
        parent_dir.as_deref(),
    )?;
    let tally = run_workers(
        worker,
        store,
        input,
        &prepared,
        reusable,
        &meter,
        parent_dir.as_deref(),
        &mut outcome,
    )
    .await?;
    let own_cost = planner.own_cost + tally.own_cost;
    sort_findings(&mut outcome.findings);

    write_summary(
        store, input, &planner, tally, &meter, prior, own_cost, &outcome,
    )?;
    Ok(outcome)
}

/// The workers of the planner's questions: write `refine-plan.json` and
/// find the parent records with the same keys.
fn plan_workers<'a>(
    store: &ArtifactStore,
    input: &RefineInput<'_>,
    planner: &'a PlannerResult,
    key: String,
    previous_plan: Option<&RefinePlanRecord>,
    parent_dir: Option<&Path>,
) -> Result<(Vec<Prepared<'a>>, BTreeMap<String, WorkerResult>), ScanError> {
    let prepared: Vec<_> = planner
        .investigations
        .iter()
        .enumerate()
        .map(|(index, investigation)| {
            let shard_id = format!("refine-{index:04}");
            let reported = if input.config.no_ledger {
                Vec::new()
            } else {
                input.ledger.reported_in(&investigation.start_files)
            };
            let prompt = worker_prompt(input.root, &shard_id, input.task, investigation, &reported);
            let key = worker_key(&prompt, input.map_model, input.map_turns);
            (shard_id, investigation, prompt, key, reported.len())
        })
        .collect();
    store.write_json(
        "refine-plan.json",
        &RefinePlanRecord {
            investigations: planner.investigations.clone(),
            planner_key: key,
            protocol: REFINE_PROTOCOL,
            reused_from: parent_dir.filter(|_| planner.reused).map(Path::to_path_buf),
            status: planner.status,
            workers: prepared
                .iter()
                .map(|(shard_id, _, _, key, reported)| PlannedWorker {
                    already_reported: *reported,
                    key: key.clone(),
                    shard_id: shard_id.clone(),
                })
                .collect(),
        },
    )?;
    let old_keys: BTreeMap<&str, &str> = previous_plan
        .iter()
        .flat_map(|plan| &plan.workers)
        .map(|worker| (worker.shard_id.as_str(), worker.key.as_str()))
        .collect();
    let mut reusable = BTreeMap::new();
    if let Some(parent) = input.parent {
        for (shard_id, _, _, key, _) in &prepared {
            if old_keys.get(shard_id.as_str()) == Some(&key.as_str())
                && let Some(result) = parent
                    .record(shard_id)?
                    .and_then(|record| record.reusable_result())
            {
                reusable.insert(shard_id.clone(), result);
            }
        }
    }

    Ok((prepared, reusable))
}

/// Write `refine-summary.json`.
#[allow(clippy::too_many_arguments)] // the summary's sources, each used once
fn write_summary(
    store: &ArtifactStore,
    input: &RefineInput<'_>,
    planner: &PlannerResult,
    tally: Tally,
    meter: &SpendMeter,
    prior: f64,
    own_cost: f64,
    outcome: &RefineOutcome,
) -> Result<(), ScanError> {
    let config = input.config;
    let planner_summary = if config.own_planner() {
        PlannerSummary::Own {
            attempts: planner.attempts,
            cost_usd: planner.planner_cost,
            model: config
                .planner_model
                .clone()
                .unwrap_or_else(|| input.map_model.to_owned()),
            outside_cap: config.planner_prices.is_some(),
            prices_per_million: config.planner_prices,
            reasoning_effort: config.planner_reasoning_effort.clone(),
            reused: planner.reused,
            status: planner.status,
        }
    } else {
        PlannerSummary::Shared {
            attempts: planner.attempts,
            reused: planner.reused,
            status: planner.status,
        }
    };
    store.write_json(
        "refine-summary.json",
        &SummaryRecord {
            asked: planner.investigations.len(),
            cap_hit: meter.stopped(),
            cap_usd: meter.cap(),
            cost_usd: own_cost,
            dispatched: tally.dispatched,
            disposition: RefineDisposition::of(planner.status, planner.investigations.len()),
            failed: outcome.failed,
            findings: outcome.findings.len(),
            over_cap: meter.spent() > meter.cap(),
            planner: planner_summary,
            prices_per_million: config.prices,
            prior_usd: prior,
            protocol: REFINE_PROTOCOL,
            questions: tally.rows,
            reused: tally.reused,
            skipped: tally.skipped,
            spent_usd: meter.spent(),
        },
    )?;
    Ok(())
}

type Prepared<'a> = (String, &'a Investigation, String, String, usize);

#[derive(Default)]
struct Tally {
    rows: Vec<QuestionRow>,
    dispatched: usize,
    reused: usize,
    skipped: usize,
    own_cost: f64,
}

/// Run, reuse or skip each worker and write `refine-NNNN.json` for each.
#[allow(clippy::too_many_arguments)] // the stage's inputs, each used once
async fn run_workers(
    worker: &dyn Worker,
    store: &ArtifactStore,
    input: &RefineInput<'_>,
    prepared: &[Prepared<'_>],
    mut reusable: BTreeMap<String, WorkerResult>,
    meter: &Arc<SpendMeter>,
    parent_dir: Option<&Path>,
    outcome: &mut RefineOutcome,
) -> Result<Tally, ScanError> {
    let config = input.config;
    let jobs = prepared
        .iter()
        .map(|(shard_id, _, prompt, _, _)| {
            let reused = reusable.remove(shard_id);
            let meter = meter.clone();
            async move {
                if let Some(result) = reused {
                    return (result, Some(true));
                }
                if !meter.try_start() {
                    let skipped = Err(WorkerFailure::NotRun(
                        "refinement budget spent before this worker started".into(),
                    ));
                    return (skipped, None);
                }
                let profile =
                    WorkerProfile::refine_worker(input.map_model, input.map_turns, meter.clone());
                let result = worker
                    .run(prompt, profile)
                    .await
                    .map_err(WorkerFailure::Run);
                meter.finish();
                (result, Some(false))
            }
        })
        .collect::<Vec<_>>();
    let mut done: Vec<(usize, (WorkerResult, Option<bool>))> = Vec::new();
    let mut stream = futures::stream::iter(
        jobs.into_iter()
            .enumerate()
            .map(|(index, job)| async move { (index, job.await) }),
    )
    .buffer_unordered(input.concurrency.max(1));
    while let Some(item) = stream.next().await {
        done.push(item);
    }
    done.sort_by_key(|(index, _)| *index);

    let mut tally = Tally::default();
    for (index, (result, ran)) in done {
        let (shard_id, investigation, ..) = &prepared[index];
        let name = format!("{shard_id}.json");
        let Some(was_reused) = ran else {
            tally.skipped += 1;
            let verdict = Verdict::new(RecordStatus::Skipped, WorkerOutcome::BudgetSkipped);
            store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
            tally.rows.push(QuestionRow::Skipped {
                findings: 0,
                outcome: WorkerOutcome::BudgetSkipped,
                question: investigation.question.clone(),
                shard_id: shard_id.clone(),
                status: RecordStatus::Skipped,
            });
            continue;
        };
        if was_reused {
            tally.reused += 1;
        } else {
            tally.dispatched += 1;
            outcome.spend.add(&result);
            tally.own_cost +=
                tokens_of(&result).map_or(0.0, |tokens| priced(config.prices, tokens));
        }
        outcome.files_read.extend(read_paths(&result, input.root));
        let (findings, mut verdict) = judge(&result, 1, shard_id, input.root, true);
        if verdict.status != RecordStatus::Complete {
            if verdict.outcome.is_infrastructure() {
                outcome.failed += 1;
            } else {
                verdict.status = RecordStatus::Settled;
            }
        }
        if was_reused {
            verdict.reused_from = parent_dir.map(Path::to_path_buf);
        }
        store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
        tally.rows.push(QuestionRow::Ran {
            error: result.as_ref().err().map(ToString::to_string),
            findings: findings.len(),
            outcome: verdict.outcome,
            property: investigation.property.clone(),
            question: investigation.question.clone(),
            reused: was_reused,
            shard_id: shard_id.clone(),
            start_files: investigation.start_files.clone(),
            status: verdict.status,
        });
        outcome.findings.extend(findings);
    }
    Ok(tally)
}

async fn run_planner(
    worker: &dyn Worker,
    store: &ArtifactStore,
    input: &RefineInput<'_>,
    original: &str,
    meter: &Arc<SpendMeter>,
    outcome: &mut RefineOutcome,
) -> Result<PlannerResult, ScanError> {
    let config = input.config;
    let planner_in_cap = config.planner_prices.is_none();
    let model = config.planner_model.as_deref().unwrap_or(input.map_model);
    let mut planner = PlannerResult {
        status: PlannerStatus::Invalid,
        investigations: Vec::new(),
        attempts: 0,
        reused: false,
        own_cost: 0.0,
        planner_cost: 0.0,
    };
    let mut prompt = original.to_owned();
    for attempt in 1..=PLANNER_ATTEMPTS {
        if planner_in_cap && !meter.try_start() {
            planner.status = PlannerStatus::Budget;
            break;
        }
        planner.attempts = attempt;
        let profile = WorkerProfile::refine_planner(
            model,
            input.planner_turns,
            PLANNER_WRAP_UP_PROMPT,
            config.planner_reasoning_effort.clone(),
            planner_in_cap.then(|| meter.clone()),
        );
        let result: WorkerResult = worker
            .run(&prompt, profile)
            .await
            .map_err(WorkerFailure::Run);
        outcome.spend.add(&result);
        let tokens = tokens_of(&result);
        if let Some(prices) = config.planner_prices {
            planner.planner_cost += tokens.map_or(0.0, |tokens| priced(prices, tokens));
        } else {
            meter.finish();
            planner.own_cost += tokens.map_or(0.0, |tokens| priced(config.prices, tokens));
        }
        outcome.files_read.extend(read_paths(&result, input.root));
        let name = format!("refine-plan-attempt-{attempt}.json");
        let text = match &result {
            Err(failure) if failure.outcome().is_infrastructure() => {
                let verdict = Verdict::new(RecordStatus::Incomplete, failure.outcome());
                store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
                planner.status = PlannerStatus::Failed;
                outcome.failed += 1;
                break;
            }
            Err(failure) => {
                let verdict = Verdict::new(RecordStatus::InvalidPlan, failure.outcome());
                store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
                store.write_json(
                    &format!("refine-plan-validation-{attempt}.json"),
                    &failure.to_string(),
                )?;
                continue;
            }
            Ok(run) => &run.text,
        };
        match parse_plan(text, input.root, input.eligible, config.max_questions) {
            Ok(parsed) => {
                let verdict = Verdict::new(RecordStatus::Complete, WorkerOutcome::Accepted);
                store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
                planner.investigations = parsed;
                planner.status = PlannerStatus::Accepted;
                break;
            }
            Err(error) => {
                let verdict = Verdict::new(RecordStatus::InvalidPlan, WorkerOutcome::InvalidPlan);
                store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
                store.write_json(
                    &format!("refine-plan-validation-{attempt}.json"),
                    &error.to_string(),
                )?;
                let invalid: String = text.chars().take(REJECTED_QUOTE_CHARS).collect();
                prompt = format!(
                    "{original}\n\nCorrect this rejected output: {invalid:?}\nValidation error: {error}"
                );
            }
        }
    }
    Ok(planner)
}
