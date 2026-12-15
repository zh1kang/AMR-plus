//! Plan generation: a read-only planner worker, with one corrected retry.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use super::plan::{Decomposition, planner_prompt};
use crate::artifact::ArtifactStore;
use crate::artifact::record::{
    RecordStatus, Verdict, WorkerFailure, WorkerOutcome, WorkerRecord, WorkerResult,
};
use crate::artifact::report::Spend;
use crate::error::ScanError;
use crate::worker::Worker;
use crate::worker::run::WorkerProfile;

/// Planner attempts; the second gets the first's validation error.
const PLAN_ATTEMPTS: usize = 2;
/// Characters of a rejected answer quoted in the retry prompt.
const REJECTED_QUOTE_CHARS: usize = 6_000;

/// The planner's settings.
pub struct PlannerInput<'a> {
    /// The task.
    pub task: &'a str,
    /// The canonical scan root.
    pub root: &'a Path,
    /// Eligible paths of the inventory, in order.
    pub paths: Vec<PathBuf>,
    /// Planner model.
    pub model: &'a str,
    /// Planner turns.
    pub turns: usize,
}

/// Ask the planner for a decomposition and record each attempt as
/// `plan-attempt-N.json`, with `plan-validation-N.json` for a rejected one.
/// A worker error ends planning without a retry.
pub async fn generate_plan(
    worker: &dyn Worker,
    store: &ArtifactStore,
    input: PlannerInput<'_>,
) -> Result<(Decomposition, Spend), ScanError> {
    let original = planner_prompt(input.task, input.root, &input.paths);
    let inventory: Arc<[PathBuf]> = Arc::from(input.paths);
    let mut prompt = original.clone();
    let mut spend = Spend::default();
    let mut attempt = 0;
    loop {
        attempt += 1;
        let profile = WorkerProfile::planner(input.model, input.turns, inventory.clone());
        let result: WorkerResult = worker
            .run(&prompt, profile)
            .await
            .map_err(WorkerFailure::Run);
        spend.add(&result);
        let name = format!("plan-attempt-{attempt}.json");
        let run = match result {
            Ok(run) => run,
            Err(failure) => {
                let verdict = Verdict::new(RecordStatus::Failed, failure.outcome());
                store.write_json(&name, &WorkerRecord::of_failure(&failure, &verdict))?;
                return Err(failure.into());
            }
        };
        let validated = Decomposition::parse(&run.text)
            .and_then(|plan| plan.selectors(input.task).map(|_| plan));
        let result: WorkerResult = Ok(run);
        match validated {
            Ok(plan) => {
                let verdict = Verdict::new(RecordStatus::Complete, WorkerOutcome::Accepted);
                store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
                return Ok((plan, spend));
            }
            Err(error) => {
                let verdict = Verdict::new(RecordStatus::InvalidPlan, WorkerOutcome::InvalidPlan);
                store.write_json(&name, &WorkerRecord::new(&result, &verdict))?;
                store.write_json(
                    &format!("plan-validation-{attempt}.json"),
                    &error.to_string(),
                )?;
                if attempt == PLAN_ATTEMPTS {
                    return Err(error.into());
                }
                let text = result.map(|run| run.text).unwrap_or_default();
                let invalid: String = text.chars().take(REJECTED_QUOTE_CHARS).collect();
                prompt = format!(
                    "{original}\n\nCorrect this rejected output: {invalid:?}\nValidation error: {error}"
                );
            }
        }
    }
}
