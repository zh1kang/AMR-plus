//! Read-only repository tools and the read scope they share.

mod file_read;
mod glob;
mod grep;
mod inventory;
mod scope;

use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::Value;

use crate::error::ToolError;
use crate::provider::{ToolCall, ToolSchema};

pub use file_read::FileRead;
pub use glob::Glob;
pub use grep::{Grep, Ripgrep};
pub use inventory::SourceInventory;
pub use scope::{OutsideScope, ReadScope, ScopedPath, admits, glob_pattern_escapes};

/// What a tool call returns to the model.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ToolOutput {
    /// Result text; for a failure, the error's display text.
    pub content: String,
    /// Whether the call failed.
    pub is_error: bool,
}

impl From<Result<String, ToolError>> for ToolOutput {
    fn from(result: Result<String, ToolError>) -> Self {
        match result {
            Ok(content) => Self {
                content,
                is_error: false,
            },
            Err(error) => Self {
                content: error.to_string(),
                is_error: true,
            },
        }
    }
}

/// A read-only tool.
#[async_trait::async_trait]
pub trait Tool: Send + Sync {
    /// Name the model calls.
    fn name(&self) -> &'static str;
    /// Description the model sees.
    fn description(&self) -> &'static str;
    /// JSON schema of the arguments.
    fn input_schema(&self) -> Value;
    /// The read-scope gate. [`ToolSet::execute`] runs it before
    /// [`Tool::call`]; the default checks the `file_path` and `path`
    /// arguments.
    fn check(&self, input: &Value, scope: &ReadScope) -> Result<(), ToolError> {
        scope.check_paths(input)
    }
    /// Run the call. Every file it opens is resolved through `scope`.
    async fn call(&self, input: &Value, scope: &ReadScope) -> Result<String, ToolError>;
}

/// The schema of `tool`.
#[must_use]
pub fn schema(tool: &dyn Tool) -> ToolSchema {
    ToolSchema {
        name: tool.name().to_owned(),
        description: tool.description().to_owned(),
        input_schema: tool.input_schema(),
    }
}

/// The tools of one worker over one read scope.
#[derive(Clone)]
pub struct ToolSet {
    scope: ReadScope,
    tools: Vec<Arc<dyn Tool>>,
}

impl ToolSet {
    /// `tools` in registration order over `scope`.
    #[must_use]
    pub fn new(scope: ReadScope, tools: Vec<Arc<dyn Tool>>) -> Self {
        Self { scope, tools }
    }

    /// The tools of a Map or Reduce worker: `FileRead`, `Grep`, `Glob`.
    /// `Grep` runs the `rg` at `rg`, or `grep -r` when it is `None`.
    #[must_use]
    pub fn worker(scope: ReadScope, rg: Option<PathBuf>) -> Self {
        Self::new(
            scope,
            vec![Arc::new(FileRead), Arc::new(Grep::new(rg)), Arc::new(Glob)],
        )
    }

    /// The worker tools and `SourceInventory` over `paths`, for the planner
    /// and the single agent.
    #[must_use]
    pub fn with_inventory(scope: ReadScope, rg: Option<PathBuf>, paths: Arc<[PathBuf]>) -> Self {
        let mut set = Self::worker(scope, rg);
        set.tools.push(Arc::new(SourceInventory::new(paths)));
        set
    }

    /// The read scope.
    #[must_use]
    pub fn scope(&self) -> &ReadScope {
        &self.scope
    }

    /// The canonical scan root.
    #[must_use]
    pub fn root(&self) -> &Path {
        self.scope.root()
    }

    /// Tools in registration order.
    #[must_use]
    pub fn tools(&self) -> &[Arc<dyn Tool>] {
        &self.tools
    }

    /// Schemas in registration order, the order a request lists them.
    #[must_use]
    pub fn schemas(&self) -> Vec<ToolSchema> {
        self.tools
            .iter()
            .map(|tool| schema(tool.as_ref()))
            .collect()
    }

    /// Run `calls` concurrently and return `(id, name, output)` for each:
    /// calls of known tools in call order, then calls of unknown tools in
    /// call order. An input that is not an object is replaced by `{}`.
    pub async fn execute(&self, calls: &[ToolCall]) -> Vec<(String, String, ToolOutput)> {
        let mut running = Vec::new();
        let mut unknown = Vec::new();
        for call in calls {
            let Some(tool) = self.tools.iter().find(|tool| tool.name() == call.name) else {
                let output = ToolOutput::from(Err(ToolError::NotFound(call.name.clone())));
                unknown.push((call.id.clone(), call.name.clone(), output));
                continue;
            };
            let tool = Arc::clone(tool);
            let scope = self.scope.clone();
            let input = if call.input.is_object() {
                call.input.clone()
            } else {
                Value::Object(serde_json::Map::new())
            };
            let task = tokio::spawn(async move {
                let result = match tool.check(&input, &scope) {
                    Ok(()) => tool.call(&input, &scope).await,
                    Err(error) => Err(error),
                };
                ToolOutput::from(result)
            });
            running.push((call.id.clone(), call.name.clone(), task));
        }
        let _abort = AbortOnDrop(
            running
                .iter()
                .map(|(_, _, task)| task.abort_handle())
                .collect(),
        );
        let mut results = Vec::with_capacity(calls.len());
        for (id, name, task) in running {
            let output = task.await.unwrap_or_else(|error| ToolOutput {
                content: format!("Task failed: {error}"),
                is_error: true,
            });
            results.push((id, name, output));
        }
        results.extend(unknown);
        results
    }
}

/// Stops the calls of an [`ToolSet::execute`] that is dropped before it
/// finishes.
struct AbortOnDrop(Vec<tokio::task::AbortHandle>);

impl Drop for AbortOnDrop {
    fn drop(&mut self) {
        for handle in &self.0 {
            handle.abort();
        }
    }
}
