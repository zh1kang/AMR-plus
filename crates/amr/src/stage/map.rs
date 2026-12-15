//! Map: one worker per batch, each answer judged and recorded.

use std::collections::BTreeSet;
use std::fmt::Write as _;
use std::path::{Path, PathBuf};

use futures::StreamExt;

use super::batch::Batch;
use crate::artifact::ArtifactStore;
use crate::artifact::record::{RecordStatus, WorkerFailure, WorkerRecord, WorkerResult, WorkerRun};
use crate::artifact::report::Spend;
use crate::error::ScanError;
use crate::finding::Finding;
use crate::finding::judge::{judge, read_paths};
use crate::finding::order::sort_findings;
use crate::scan::parent::ParentRun;
use crate::stage::plan::SEVERITY_RUBRIC;
use crate::worker::Worker;
use crate::worker::run::WorkerProfile;

/// Size above which a Map prompt is not sent.
pub const MAP_PROMPT_LIMIT: usize = 48_000;

/// The Map prompt of `batch`. Paths are absolute so the read tools resolve
/// them from any working directory.
#[must_use]
pub fn map_prompt(preamble: &str, root: &Path, batch: &Batch) -> String {
    let mut signals = String::new();
    for (index, signal) in batch.signals.iter().enumerate() {
        let line = signal
            .line
            .map(|line| format!(":{line}"))
            .unwrap_or_default();
        // Writing to a String cannot fail.
        let _ = writeln!(
            signals,
            "- {}: {}{} [{}] {}",
            index + 1,
            root.join(&signal.file).display(),
            line,
            signal.selector_id,
            signal.evidence
        );
    }
    format!(
        "{preamble}\n\nSEVERITY RUBRIC:\n{SEVERITY_RUBRIC}\n\nREPOSITORY ROOT: {root}\nSHARD: {id}\n\n\
Investigate each candidate signal below. Read the real code with your read-only tools \
(use the absolute paths given):\n{signals}\n\
Respond with ONLY a single fenced ```json block matching this schema:\n\
{{\"findings\": [ {{\"id\": string, \"cwe\": string|null, \"file\": string, \
\"line_range\": [int,int]|null, \"severity\": \"P0\"|\"P1\"|\"P2\", \"confidence\": number, \
\"title\": string, \"root_cause\": string, \"exploit_preconditions\": string, \"evidence\": string}} ]}}\n\
If the shard contains no supported finding, set findings to an empty array.\n\
Report defensive source locations and concise code evidence only. Leave exploit_preconditions blank. Do not include payloads, exploit instructions or reproduction steps.\n\
Also include a top-level \"dispositions\" array with exactly one object per numbered candidate, each with \"candidate\" (1-based integer) and \"status\" (\"investigated\" or \"unresolved\").",
        root = root.display(),
        id = batch.id,
    )
}

/// What a shard does in this attempt.
#[derive(Debug, Clone, PartialEq)]
pub enum ShardPlan {
    /// Run a worker.
    Run,
    /// Reuse the parent's complete run.
    Reuse(WorkerRun),
    /// Keep the parent's failure: a refinement does not run Map again.
    KeepFailed,
}

/// The plan of the shard at `index`, given the parent's complete run of it.
/// Only the parent's first `resume_count` shards are its own.
#[must_use]
pub fn on_resume(
    index: usize,
    resume_count: usize,
    completed: Option<WorkerRun>,
    refine: bool,
) -> ShardPlan {
    match completed {
        _ if index >= resume_count => ShardPlan::Run,
        Some(run) => ShardPlan::Reuse(run),
        None if refine => ShardPlan::KeepFailed,
        None => ShardPlan::Run,
    }
}

/// Settings of the Map stage.
pub struct MapInput<'a> {
    /// The canonical scan root.
    pub root: &'a Path,
    /// The opening of every Map prompt.
    pub preamble: &'a str,
    /// The batches.
    pub batches: &'a [Batch],
    /// Map model.
    pub model: &'a str,
    /// Map turns.
    pub turns: usize,
    /// One final no-tools turn.
    pub wrap_up: bool,
    /// Workers in flight.
    pub concurrency: usize,
    /// The resumed attempt and how many of its shards are reusable.
    pub parent: Option<(&'a ParentRun, usize)>,
    /// A refinement follows, so failed parent shards stay failed.
    pub refine: bool,
}

/// What Map produced.
#[derive(Debug, Default)]
pub struct MapOutput {
    /// Findings of every shard, sorted.
    pub findings: Vec<Finding>,
    /// Shards without an accepted result.
    pub unresolved: BTreeSet<String>,
    /// Shards dispatched or reused.
    pub dispatched: usize,
    /// Files read without an error, relative to the root.
    pub files_read: BTreeSet<String>,
    /// What the workers of this attempt cost.
    pub spend: Spend,
}

/// Run, reuse or keep every shard, and write `shard-NNNN.json` for each.
pub async fn run_map(
    worker: &dyn Worker,
    store: &ArtifactStore,
    input: &MapInput<'_>,
) -> Result<MapOutput, ScanError> {
    let jobs = input
        .batches
        .iter()
        .enumerate()
        .map(|(index, batch)| async move {
            let completed = match input.parent {
                Some((parent, count)) if index < count => parent.completed(&batch.id)?,
                _ => None,
            };
            let resume_count = input.parent.map_or(0, |(_, count)| count);
            let parent_dir = || input.parent.map(|(parent, _)| parent.dir().to_path_buf());
            let (result, reused_from): (WorkerResult, Option<PathBuf>) =
                match on_resume(index, resume_count, completed, input.refine) {
                    ShardPlan::Reuse(run) => (Ok(run), parent_dir()),
                    ShardPlan::KeepFailed => (
                        Err(WorkerFailure::NotRun(
                            "first-pass shard did not complete; a refinement does not run it again"
                                .into(),
                        )),
                        parent_dir(),
                    ),
                    ShardPlan::Run => {
                        let prompt = map_prompt(input.preamble, input.root, batch);
                        let result = if prompt.len() > MAP_PROMPT_LIMIT {
                            Err(WorkerFailure::NotRun(
                                "MAP prompt exceeds the size limit".into(),
                            ))
                        } else {
                            let profile =
                                WorkerProfile::map(input.model, input.turns, input.wrap_up);
                            worker
                                .run(&prompt, profile)
                                .await
                                .map_err(WorkerFailure::Run)
                        };
                        (result, None)
                    }
                };
            let (findings, mut verdict) =
                judge(&result, batch.signals.len(), &batch.id, input.root, false);
            verdict.reused_from.clone_from(&reused_from);
            store.write_json(
                &format!("{}.json", batch.id),
                &WorkerRecord::new(&result, &verdict),
            )?;
            Ok::<_, ScanError>((index, result, reused_from, findings, verdict.status))
        });
    let mut done: Vec<_> = futures::stream::iter(jobs)
        .buffer_unordered(input.concurrency.max(1))
        .collect::<Vec<_>>()
        .await
        .into_iter()
        .collect::<Result<_, _>>()?;
    // Totals and findings follow batch order, whatever order workers end in.
    done.sort_by_key(|(index, ..)| *index);
    let mut output = MapOutput::default();
    for (index, result, reused_from, findings, status) in done {
        output.dispatched += 1;
        output.files_read.extend(read_paths(&result, input.root));
        if reused_from.is_none() {
            output.spend.add(&result);
        }
        output.findings.extend(findings);
        if status != RecordStatus::Complete {
            output.unresolved.insert(input.batches[index].id.clone());
        }
    }
    sort_findings(&mut output.findings);
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn on_resume_should_reuse_complete_parent_shards_only() {
        let run = WorkerRun::default();
        assert_eq!(
            on_resume(0, 2, Some(run.clone()), false),
            ShardPlan::Reuse(run.clone())
        );
        assert_eq!(on_resume(2, 2, Some(run), false), ShardPlan::Run);
        assert_eq!(on_resume(1, 2, None, false), ShardPlan::Run);
        assert_eq!(on_resume(1, 2, None, true), ShardPlan::KeepFailed);
        assert_eq!(on_resume(3, 2, None, true), ShardPlan::Run);
    }
}
