//! Worker records (`shard-NNNN.json`, `reduce-NNNN.json`, `refine-NNNN.json`,
//! `plan-attempt-N.json`, ...) and the checkpoint they carry.
//!
//! Field order: the fork wrote these records through `serde_json::Value`,
//! whose maps are sorted, so every struct here declares its fields in
//! alphabetical order to produce the same bytes.

use std::path::PathBuf;

use serde::{Deserialize, Serialize};

/// Why a worker record was or was not accepted.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WorkerOutcome {
    /// The answer passed every check.
    Accepted,
    /// The worker used every turn without an answer.
    TurnLimit,
    /// The model used its whole output budget without answer text.
    OutputLimit,
    /// The provider failed after retries, or its stream broke off.
    ProviderError,
    /// The run was cancelled.
    Cancelled,
    /// The model declined.
    Refused,
    /// The worker failed before or outside a model run.
    Failed,
    /// No parseable structured answer.
    InvalidOutput,
    /// Not every candidate was resolved.
    UnresolvedCandidates,
    /// A finding named a file or line outside the snapshot.
    InvalidLocation,
    /// A planner answer failed validation.
    InvalidPlan,
    /// A refinement worker was not started because the budget was spent.
    BudgetSkipped,
}

impl WorkerOutcome {
    /// An infrastructure failure, which another attempt may fix.
    #[must_use]
    pub fn is_infrastructure(self) -> bool {
        matches!(self, Self::ProviderError | Self::Failed | Self::Cancelled)
    }

    /// The outcome of an external harness's terminal word.
    #[must_use]
    pub fn from_harness_word(word: &str) -> Self {
        match word {
            "max_turns" => Self::TurnLimit,
            "max_tokens" => Self::OutputLimit,
            "cancelled" | "aborted" => Self::Cancelled,
            "refusal" | "refused" => Self::Refused,
            "error" => Self::ProviderError,
            _ => Self::Failed,
        }
    }
}

/// The resume key of a record.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RecordStatus {
    /// Accepted; a resumed scan reuses it.
    Complete,
    /// Not accepted; a resumed scan runs it again.
    Incomplete,
    /// A refinement answer that another run would not fix; reused as it is.
    Settled,
    /// A refinement worker that the budget did not start.
    Skipped,
    /// A planner attempt that stopped on a worker error.
    Failed,
    /// A planner answer that failed validation.
    InvalidPlan,
}

/// One read a worker made, as its read tool reported it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SourceRead {
    /// The tool returned an error.
    pub error: bool,
    /// The range came from a read tool, not inferred from a shell command.
    #[serde(default = "default_true")]
    pub exact: bool,
    /// First numbered line returned.
    pub first_line: Option<usize>,
    /// Last numbered line returned.
    pub last_line: Option<usize>,
    /// The path as the worker gave it.
    pub path: String,
    /// Bytes of the tool result.
    pub returned_bytes: usize,
    /// The result mentions a truncation.
    pub truncated: bool,
}

fn default_true() -> bool {
    true
}

/// What one worker did: its answer, usage and reads. A complete record keeps
/// it as the `checkpoint` a resumed scan reuses.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct WorkerRun {
    /// Cached input tokens.
    pub cache_read_tokens: u64,
    /// Cache write tokens.
    pub cache_write_tokens: u64,
    /// Text before each continuation.
    pub continuations: Vec<String>,
    /// Legacy cost from the built-in price table.
    pub cost_usd: f64,
    /// Wall time.
    pub elapsed_ms: u64,
    /// The invocation that paid for this run; kept when the run is reused.
    #[serde(default)]
    pub execution_id: String,
    /// Uncached input tokens.
    pub input_tokens: u64,
    /// Output tokens, reasoning included.
    pub output_tokens: u64,
    /// File reads.
    pub reads: Vec<SourceRead>,
    /// The final answer: the text after the last tool call.
    pub text: String,
    /// Number of tool calls.
    #[serde(default)]
    pub tool_call_count: usize,
    /// Names of the first 128 tool calls.
    pub tool_calls: Vec<String>,
    /// Model requests of the run; `None` when a harness does not report it.
    #[serde(default)]
    pub turns_used: Option<usize>,
    /// Whether the no-tools wrap-up turn ran.
    #[serde(default)]
    pub wrap_up_ran: bool,
}

impl WorkerRun {
    /// Tokens as `[input, cached input, output, cache write]`.
    #[must_use]
    pub fn tokens(&self) -> [u64; 4] {
        [
            self.input_tokens,
            self.cache_read_tokens,
            self.output_tokens,
            self.cache_write_tokens,
        ]
    }
}

/// Token usage as a record states it.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct RecordUsage {
    /// Cache write tokens.
    pub cache_creation: u64,
    /// Cached input tokens.
    pub cached_input: u64,
    /// Uncached input tokens.
    pub input: u64,
    /// Output tokens.
    pub output: u64,
}

/// One worker record file.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct WorkerRecord {
    /// The run, when the status is complete or settled.
    pub checkpoint: Option<WorkerRun>,
    /// Text before each continuation.
    pub continuations: Option<Vec<String>>,
    /// Wall time of the run.
    pub elapsed_ms: Option<u64>,
    /// The error, when the worker failed.
    pub error: Option<String>,
    /// The invocation id.
    pub execution_id: Option<String>,
    /// Findings dropped for an invalid location.
    pub invalid_findings: usize,
    /// The audit outcome.
    pub outcome: WorkerOutcome,
    /// File reads.
    pub reads: Option<Vec<SourceRead>>,
    /// The answer text.
    pub response: Option<String>,
    /// The attempt a reused run came from.
    pub reused_from: Option<PathBuf>,
    /// The resume key.
    pub status: RecordStatus,
    /// Number of tool calls.
    pub tool_call_count: Option<usize>,
    /// Names of the first 128 tool calls.
    pub tool_calls: Option<Vec<String>>,
    /// Model requests of the run.
    pub turns_used: Option<usize>,
    /// One-based candidates the answer did not resolve.
    pub unresolved_candidates: Vec<usize>,
    /// Token usage.
    pub usage: Option<RecordUsage>,
    /// Whether the wrap-up turn ran.
    pub wrap_up_ran: Option<bool>,
}

/// A judged worker result, ready to be recorded.
#[derive(Debug, Clone, PartialEq)]
pub struct Verdict {
    /// The resume key.
    pub status: RecordStatus,
    /// The audit outcome.
    pub outcome: WorkerOutcome,
    /// One-based candidates the answer did not resolve.
    pub unresolved_candidates: Vec<usize>,
    /// Findings dropped for an invalid location.
    pub invalid_findings: usize,
    /// The attempt a reused run came from.
    pub reused_from: Option<PathBuf>,
}

impl Verdict {
    /// A verdict with no unresolved candidates or invalid findings.
    #[must_use]
    pub fn new(status: RecordStatus, outcome: WorkerOutcome) -> Self {
        Self {
            status,
            outcome,
            unresolved_candidates: Vec::new(),
            invalid_findings: 0,
            reused_from: None,
        }
    }
}

/// The run of a worker result, whether it succeeded or failed with a partial run.
#[must_use]
pub fn run_of(result: &WorkerResult) -> Option<&WorkerRun> {
    match result {
        Ok(run) => Some(run),
        Err(WorkerFailure::Run(error)) => Some(&error.run),
        Err(WorkerFailure::NotRun(_)) => None,
    }
}

/// Why a worker produced no usable run.
#[derive(Debug, thiserror::Error)]
pub enum WorkerFailure {
    /// The worker ran and stopped; the partial run is kept.
    #[error(transparent)]
    Run(#[from] crate::error::WorkerError),
    /// The worker was not run (for example a kept first-pass failure).
    #[error("invalid input: {0}")]
    NotRun(String),
}

impl WorkerFailure {
    /// The audit outcome of this failure.
    #[must_use]
    pub fn outcome(&self) -> WorkerOutcome {
        match self {
            Self::Run(error) => error.outcome,
            Self::NotRun(_) => WorkerOutcome::Failed,
        }
    }
}

/// What a worker invocation returned.
pub type WorkerResult = Result<WorkerRun, WorkerFailure>;

impl WorkerRecord {
    /// The record of `result` with `verdict`.
    #[must_use]
    pub fn new(result: &WorkerResult, verdict: &Verdict) -> Self {
        Self::build(
            run_of(result),
            result.as_ref().err().map(ToString::to_string),
            verdict,
        )
    }

    /// The record of a failed worker with `verdict`.
    #[must_use]
    pub fn of_failure(failure: &WorkerFailure, verdict: &Verdict) -> Self {
        let run = match failure {
            WorkerFailure::Run(error) => Some(error.run.as_ref()),
            WorkerFailure::NotRun(_) => None,
        };
        Self::build(run, Some(failure.to_string()), verdict)
    }

    fn build(run: Option<&WorkerRun>, error: Option<String>, verdict: &Verdict) -> Self {
        let keep = matches!(
            verdict.status,
            RecordStatus::Complete | RecordStatus::Settled
        );
        Self {
            checkpoint: run.filter(|_| keep).cloned(),
            continuations: run.map(|run| run.continuations.clone()),
            elapsed_ms: run.map(|run| run.elapsed_ms),
            error,
            execution_id: run.map(|run| run.execution_id.clone()),
            invalid_findings: verdict.invalid_findings,
            outcome: verdict.outcome,
            reads: run.map(|run| run.reads.clone()),
            response: run.map(|run| run.text.clone()),
            reused_from: verdict.reused_from.clone(),
            status: verdict.status,
            tool_call_count: run.map(|run| run.tool_call_count.max(run.tool_calls.len())),
            tool_calls: run.map(|run| run.tool_calls.clone()),
            turns_used: run.and_then(|run| run.turns_used),
            unresolved_candidates: verdict.unresolved_candidates.clone(),
            usage: run.map(|run| RecordUsage {
                cache_creation: run.cache_write_tokens,
                cached_input: run.cache_read_tokens,
                input: run.input_tokens,
                output: run.output_tokens,
            }),
            wrap_up_ran: run.map(|run| run.wrap_up_ran),
        }
    }

    /// The tokens of this record, `[input, cached input, output, cache write]`.
    #[must_use]
    pub fn tokens(&self) -> Option<[u64; 4]> {
        self.usage.map(|usage| {
            [
                usage.input,
                usage.cached_input,
                usage.output,
                usage.cache_creation,
            ]
        })
    }

    /// The result this record stands for, rebuilt from its checkpoint: a
    /// settled run that ended in an error is rebuilt as that error, so judging
    /// it again gives the same verdict.
    #[must_use]
    pub fn reusable_result(&self) -> Option<WorkerResult> {
        let run = self.checkpoint.clone()?;
        match (&self.status, &self.error) {
            (RecordStatus::Complete, _) | (RecordStatus::Settled, None) => Some(Ok(run)),
            (RecordStatus::Settled, Some(reason)) => {
                Some(Err(WorkerFailure::Run(crate::error::WorkerError {
                    reason: reason.trim_start_matches("worker error: ").to_string(),
                    outcome: self.outcome,
                    run: Box::new(run),
                })))
            }
            _ => None,
        }
    }
}
