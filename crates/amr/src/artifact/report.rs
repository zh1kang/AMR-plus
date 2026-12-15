//! Run-level records: `report.json`, `failure.json`, `budget.json` and
//! `harness.json`.
//!
//! `ScanReport`, `Execution` and `Coverage` keep the field order of the
//! fork's typed structs. The other records were built as JSON maps, so their
//! fields are declared in alphabetical order.

use std::collections::BTreeSet;

use serde::{Deserialize, Serialize};

use super::record::WorkerOutcome;
use crate::finding::{Finding, Severity};

/// Whether the scan covered what it set out to cover.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ExecutionStatus {
    /// Only a refinement preview ran.
    Planned,
    /// Every stage completed.
    Complete,
    /// See the incomplete causes.
    Incomplete,
    /// The plan selected nothing to dispatch.
    NoDispatch,
}

/// Whether the reducer accepted every group.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReducerStatus {
    /// No reducer ran.
    Skipped,
    /// Every group has an accepted decision.
    Complete,
    /// Some groups passed through unreviewed.
    Incomplete,
}

/// Why a scan is incomplete.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum IncompleteCause {
    /// A Map shard has no accepted result.
    UnresolvedShards,
    /// A reduce group passed through unreviewed.
    ReducerFallback,
    /// A file could not be read.
    InventoryIncomplete,
    /// The snapshot changed during the scan.
    SnapshotChanged,
    /// The provider refused requests or a limit was passed.
    BudgetExceeded,
    /// A second-pass shard has no accepted result.
    EscalationFailed,
    /// A refinement worker failed.
    RefineFailed,
    /// The single agent's or a board worker's result was not recorded.
    Unrecorded,
}

/// What the scan covered.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Coverage {
    /// Eligible files.
    pub eligible_files: usize,
    /// Eligible files in some selector's scope.
    pub in_scope_files: usize,
    /// Files with a signal.
    pub signal_files: usize,
    /// Map shards.
    pub queued_shards: usize,
    /// Map shards dispatched or reused.
    pub dispatched_shards: usize,
    /// Map shards without an accepted result.
    pub unresolved_shards: usize,
    /// Distinct files read without an error.
    pub files_read: usize,
    /// Reduce groups passed through unreviewed.
    pub reducer_fallback_groups: usize,
    /// Findings in those groups.
    #[serde(default)]
    pub reducer_fallback_findings: usize,
    /// Second-pass shards without an accepted result.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub escalation_failed_shards: usize,
    /// Refinement workers that failed.
    #[serde(default, skip_serializing_if = "is_zero")]
    pub refine_failed_workers: usize,
}

#[allow(clippy::trivially_copy_pass_by_ref)] // serde passes a reference
fn is_zero(count: &usize) -> bool {
    *count == 0
}

/// The audited part of a report.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Execution {
    /// `generated` or `saved`.
    pub mode: String,
    /// Completion status.
    pub status: ExecutionStatus,
    /// SHA-256 of `plan.json`.
    pub plan_sha256: String,
    /// Reducer status.
    pub reducer: ReducerStatus,
    /// The snapshot hash after the scan equals the plan's.
    pub snapshot_unchanged: bool,
    /// Provider-reported cost, when every request was priced.
    pub estimated_cost_usd: Option<f64>,
    /// Files of the reported findings, sorted.
    pub predicted_files: Vec<String>,
    /// Coverage.
    #[serde(default)]
    pub coverage: Coverage,
    /// Why the scan is incomplete.
    #[serde(default)]
    pub incomplete_causes: BTreeSet<IncompleteCause>,
}

impl Execution {
    /// Record `cause` and mark the scan incomplete.
    pub fn mark_incomplete(&mut self, cause: IncompleteCause) {
        self.incomplete_causes.insert(cause);
        self.status = ExecutionStatus::Incomplete;
    }
}

/// Input and output tokens.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct TokenTotals {
    /// Input tokens, cached and cache writes included.
    pub input: u64,
    /// Output tokens.
    pub output: u64,
}

/// `report.json`, also printed as the scan result.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ScanReport {
    /// Always `agentic`.
    pub profile: String,
    /// The canonical scan root.
    pub repo_root: String,
    /// Files with a signal.
    pub scanned_files: usize,
    /// Files without a signal.
    pub dropped_files: usize,
    /// Signals.
    pub signals: usize,
    /// Map shards.
    pub shards: usize,
    /// Failed workers and reduce groups.
    #[serde(default)]
    pub worker_failures: usize,
    /// Reported findings, most severe first.
    pub findings: Vec<Finding>,
    /// Always empty; kept for the format.
    pub chains: Vec<serde_json::Value>,
    /// Legacy cost from the built-in price table.
    pub cost_usd: f64,
    /// Tokens of the requests this scan paid for.
    pub tokens: TokenTotals,
    /// Wall time.
    pub duration_ms: u128,
    /// Always false.
    pub incremental: bool,
    /// Always null.
    #[serde(default)]
    pub base_commit: Option<String>,
    /// The audited part.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub execution: Option<Execution>,
}

impl ScanReport {
    /// Findings at or above `threshold`.
    #[must_use]
    pub fn findings_at_or_above(&self, threshold: Severity) -> usize {
        self.findings
            .iter()
            .filter(|finding| finding.severity.rank() >= threshold.rank())
            .count()
    }

    /// Whether a clean result cannot be trusted: failed workers, no dispatch
    /// or an incomplete execution.
    #[must_use]
    pub fn is_incomplete(&self) -> bool {
        let status = self.execution.as_ref().map(|execution| execution.status);
        self.worker_failures > 0
            || matches!(
                status,
                Some(ExecutionStatus::NoDispatch | ExecutionStatus::Incomplete)
            )
    }
}

/// `failure.json`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FailureRecord {
    /// The error text.
    pub error: String,
    /// `generated` or `saved`.
    pub mode: String,
    /// The audit outcome.
    pub outcome: WorkerOutcome,
    /// Always `failed`.
    pub status: String,
}

/// What the workers of a scan cost, from their runs.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Spend {
    /// Legacy cost.
    pub cost_usd: f64,
    /// Tokens.
    pub tokens: TokenTotals,
}

impl Spend {
    /// Add the run of `result`, if it has one.
    pub fn add(&mut self, result: &super::record::WorkerResult) {
        if let Some(run) = super::record::run_of(result) {
            self.cost_usd += run.cost_usd;
            self.tokens.input += run.input_tokens + run.cache_read_tokens + run.cache_write_tokens;
            self.tokens.output += run.output_tokens;
        }
    }

    /// Add another total.
    pub fn absorb(&mut self, other: Spend) {
        self.cost_usd += other.cost_usd;
        self.tokens.input += other.tokens.input;
        self.tokens.output += other.tokens.output;
    }
}
