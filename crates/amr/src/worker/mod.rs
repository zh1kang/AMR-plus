//! One model worker: a confined turn loop over read-only tools, with
//! compaction, continuations and an optional final no-tools turn.

pub mod compact;
pub mod history;
pub mod meter;
pub mod run;
pub mod turn;

use std::path::PathBuf;
use std::sync::Arc;

use crate::artifact::record::WorkerRun;
use crate::error::WorkerError;
use crate::provider::{ChatProvider, ToolCall, ToolSchema};
use crate::tool::{ReadScope, ToolOutput, ToolSet};
use run::WorkerProfile;

/// The tools a worker role gets.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Tools {
    /// No tools: the request carries no tool schemas.
    None,
    /// `FileRead`, `Grep` and `Glob` under the scan root.
    Read,
    /// The read tools and `SourceInventory` over these paths.
    ReadWithInventory(Arc<[PathBuf]>),
}

/// Runs one worker assignment. The kind of worker is a run-time choice.
#[async_trait::async_trait]
pub trait Worker: Send + Sync {
    /// Run `prompt` under `profile`.
    async fn run(&self, prompt: &str, profile: WorkerProfile) -> Result<WorkerRun, WorkerError>;
}

/// Builds the tool executor of a role.
pub type ToolFactory = dyn Fn(&Tools) -> Box<dyn ToolExecutor> + Send + Sync;

/// An in-process worker over a model provider.
pub struct ModelWorker {
    provider: Arc<dyn ChatProvider>,
    tools: Box<ToolFactory>,
    output_tokens: u64,
}

impl ModelWorker {
    /// A worker whose requests ask for `output_tokens`.
    #[must_use]
    pub fn new(
        provider: Arc<dyn ChatProvider>,
        tools: Box<ToolFactory>,
        output_tokens: u64,
    ) -> Self {
        Self {
            provider,
            tools,
            output_tokens,
        }
    }
}

#[async_trait::async_trait]
impl Worker for ModelWorker {
    async fn run(&self, prompt: &str, profile: WorkerProfile) -> Result<WorkerRun, WorkerError> {
        let tools = (self.tools)(&profile.tools);
        run::run_worker(
            self.provider.as_ref(),
            tools.as_ref(),
            profile,
            prompt,
            self.output_tokens,
        )
        .await
    }
}

/// The tools a worker may call.
#[async_trait::async_trait]
pub trait ToolExecutor: Send + Sync {
    /// Schemas in request order; empty for a worker without tools.
    fn schemas(&self) -> Vec<ToolSchema>;
    /// Run `calls` and return `(id, name, output)` in result order.
    async fn execute(&self, calls: &[ToolCall]) -> Vec<(String, String, ToolOutput)>;
}

#[async_trait::async_trait]
impl ToolExecutor for ToolSet {
    fn schemas(&self) -> Vec<ToolSchema> {
        ToolSet::schemas(self)
    }

    async fn execute(&self, calls: &[ToolCall]) -> Vec<(String, String, ToolOutput)> {
        ToolSet::execute(self, calls).await
    }
}

/// The tool factory of a scan over `scope`: `Grep` runs the `rg` at `rg`.
#[must_use]
pub fn read_tools(scope: ReadScope, rg: Option<PathBuf>) -> Box<ToolFactory> {
    Box::new(move |tools: &Tools| -> Box<dyn ToolExecutor> {
        match tools {
            Tools::None => Box::new(NoTools),
            Tools::Read => Box::new(ToolSet::worker(scope.clone(), rg.clone())),
            Tools::ReadWithInventory(paths) => Box::new(ToolSet::with_inventory(
                scope.clone(),
                rg.clone(),
                Arc::clone(paths),
            )),
        }
    })
}

/// A worker without tools: every call is answered as unknown.
pub struct NoTools;

#[async_trait::async_trait]
impl ToolExecutor for NoTools {
    fn schemas(&self) -> Vec<ToolSchema> {
        Vec::new()
    }

    async fn execute(&self, calls: &[ToolCall]) -> Vec<(String, String, ToolOutput)> {
        calls
            .iter()
            .map(|call| {
                (
                    call.id.clone(),
                    call.name.clone(),
                    ToolOutput::from(Err(crate::error::ToolError::NotFound(call.name.clone()))),
                )
            })
            .collect()
    }
}
