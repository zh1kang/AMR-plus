//! Error types, one enum per subsystem, and the scan error that unites them.

use std::path::{Path, PathBuf};

use crate::artifact::record::{WorkerOutcome, WorkerRun};

/// An invalid combination or value of scan settings.
#[derive(Debug, thiserror::Error)]
pub enum ConfigError {
    /// A setting is outside its allowed range or conflicts with another.
    #[error("invalid input: {0}")]
    Invalid(String),
}

/// A failure to create, write or read an artifact.
#[derive(Debug, thiserror::Error)]
pub enum ArtifactError {
    /// The artifact directory has no usable name.
    #[error("invalid input: artifact directory must name a new directory: {}", .0.display())]
    Location(PathBuf),
    /// The artifact directory would be inside the scanned repository.
    #[error("invalid input: artifact directory must be outside the scan root: {}", .0.display())]
    InsideScanRoot(PathBuf),
    /// An artifact of this name was already written.
    #[error("artifact already exists: {}", .0.display())]
    Exists(PathBuf),
    /// A file system operation failed.
    #[error("io error: {}: {source}", path.display())]
    Io {
        /// The file or directory.
        path: PathBuf,
        /// The underlying error.
        source: std::io::Error,
    },
    /// A JSON artifact could not be encoded or decoded.
    #[error("could not parse {}: {source}", path.display())]
    Json {
        /// The file.
        path: PathBuf,
        /// The underlying error.
        source: serde_json::Error,
    },
}

impl ArtifactError {
    pub(crate) fn io(path: &Path, source: std::io::Error) -> Self {
        Self::Io {
            path: path.to_path_buf(),
            source,
        }
    }

    pub(crate) fn json(path: &Path, source: serde_json::Error) -> Self {
        Self::Json {
            path: path.to_path_buf(),
            source,
        }
    }
}

/// A failure to read the repository inventory.
#[derive(Debug, thiserror::Error)]
pub enum InventoryError {
    /// The scan root is not a readable directory.
    #[error("invalid input: scan path is not a readable directory: {}", .0.display())]
    NotADirectory(PathBuf),
    /// A directory of the tree could not be listed.
    #[error("invalid input: could not enumerate scan scope: {0}")]
    Enumerate(String),
    /// At least one file could not be read.
    #[error("invalid input: repository inventory contains unreadable files")]
    Unreadable,
}

/// A failure to obtain or validate a plan.
#[derive(Debug, thiserror::Error)]
pub enum PlanError {
    /// The task text is empty or too long.
    #[error("invalid input: task must contain 1–8192 bytes")]
    Task,
    /// The saved plan file is too large.
    #[error("invalid input: saved plan exceeds 64 KiB")]
    TooLarge,
    /// The plan text could not be parsed.
    #[error("could not parse worker output: {0}")]
    Parse(String),
    /// The plan parsed but failed validation.
    #[error("invalid input: {0}")]
    Invalid(String),
    /// The saved plan was made for another task, schema or snapshot.
    #[error("invalid input: saved plan does not match this schema, task, or repository snapshot")]
    Mismatch,
}

/// The repository changed while the scan ran.
#[derive(Debug, thiserror::Error)]
pub enum SnapshotError {
    /// The selection pass saw other contents than the planner.
    #[error("invalid input: repository changed after planning")]
    ChangedAfterPlanning,
}

/// A resumed scan does not match its parent attempt.
#[derive(Debug, thiserror::Error)]
pub enum ResumeError {
    /// The identity or plan differs.
    #[error("invalid input: resume configuration or plan differs from the checkpoint")]
    Identity,
    /// The work queue differs.
    #[error("invalid input: resume assignments differ from the checkpoint")]
    Assignments,
    /// A refinement preview needs every shard of the parent.
    #[error(
        "invalid input: a refinement preview needs every first-pass shard in the resumed attempt"
    )]
    PreviewIncomplete,
}

/// A failed model request after the retry policy.
#[derive(Debug, Clone, thiserror::Error)]
pub enum ProviderError {
    /// The key was refused.
    #[error("authentication failed: {0}")]
    Auth(String),
    /// Status 429 after every retry.
    #[error("rate limited (retry after {retry_after_ms}ms)")]
    RateLimited {
        /// The wait the provider asked for.
        retry_after_ms: u64,
    },
    /// Status 529 after every retry.
    #[error("provider overloaded")]
    Overloaded,
    /// Status 413.
    #[error("request too large: {0}")]
    RequestTooLarge(String),
    /// A client error other than the ones above; not retried.
    #[error("request rejected with status {status}: {body}")]
    Rejected {
        /// The HTTP status.
        status: u16,
        /// The response body.
        body: String,
    },
    /// A server error, a transport error or a broken stream.
    #[error("network error: {0}")]
    Network(String),
    /// The stream ended in a state that is not retried.
    #[error("{0}")]
    Stream(String),
    /// The model is not in the run's allowed list.
    #[error("model fallback is disabled for audited runs: {0}")]
    ModelNotAllowed(String),
    /// Every retry was used.
    #[error("request retry policy exhausted: {0}")]
    RetriesExhausted(Box<ProviderError>),
}

/// A read-only tool call that failed. The text is returned to the model.
#[derive(Debug, Clone, thiserror::Error)]
pub enum ToolError {
    /// A path outside the scope or a hidden path.
    #[error("Permission denied: {0}")]
    PermissionDenied(String),
    /// Bad arguments.
    #[error("Invalid input: {0}")]
    InvalidInput(String),
    /// The tool ran and failed.
    #[error("Tool execution failed: {0}")]
    ExecutionFailed(String),
    /// The model named a tool that the worker does not have.
    #[error("Tool '{0}' not found")]
    NotFound(String),
}

/// A worker that did not return a usable run. It keeps the partial run so
/// usage and reads are never lost.
#[derive(Debug, thiserror::Error)]
#[error("worker error: {reason}")]
pub struct WorkerError {
    /// Why the worker stopped.
    pub reason: String,
    /// The audit outcome.
    pub outcome: WorkerOutcome,
    /// What the worker did before it stopped.
    pub run: Box<WorkerRun>,
}

/// Any error that stops a scan. `failure.json` records it.
#[derive(Debug, thiserror::Error)]
pub enum ScanError {
    /// Invalid settings.
    #[error(transparent)]
    Config(#[from] ConfigError),
    /// Artifact I/O.
    #[error(transparent)]
    Artifact(#[from] ArtifactError),
    /// Inventory.
    #[error(transparent)]
    Inventory(#[from] InventoryError),
    /// Planning.
    #[error(transparent)]
    Plan(#[from] PlanError),
    /// A worker failed where the scan cannot continue without it.
    #[error(transparent)]
    Worker(#[from] WorkerError),
    /// Resume mismatch.
    #[error(transparent)]
    Resume(#[from] ResumeError),
    /// Snapshot changed.
    #[error(transparent)]
    Snapshot(#[from] SnapshotError),
}

impl From<crate::artifact::record::WorkerFailure> for ScanError {
    fn from(failure: crate::artifact::record::WorkerFailure) -> Self {
        match failure {
            crate::artifact::record::WorkerFailure::Run(error) => Self::Worker(error),
            crate::artifact::record::WorkerFailure::NotRun(reason) => {
                Self::Config(ConfigError::Invalid(reason))
            }
        }
    }
}

impl ScanError {
    /// The audit outcome that `failure.json` records for this error.
    #[must_use]
    pub fn outcome(&self) -> WorkerOutcome {
        match self {
            Self::Worker(error) => error.outcome,
            _ => WorkerOutcome::Failed,
        }
    }
}
