//! `SourceInventory`: pages of the eligible snapshot paths.

use std::path::PathBuf;
use std::sync::Arc;

use serde_json::{Value, json};

use super::{ReadScope, Tool};
use crate::error::ToolError;

/// Paths per page.
const PAGE: usize = 64;

/// Lists the eligible paths of the snapshot, a page at a time.
pub struct SourceInventory {
    paths: Arc<[PathBuf]>,
}

impl SourceInventory {
    /// The inventory of `paths`, relative to the root and in order.
    #[must_use]
    pub fn new(paths: Arc<[PathBuf]>) -> Self {
        Self { paths }
    }
}

#[async_trait::async_trait]
impl Tool for SourceInventory {
    fn name(&self) -> &'static str {
        "SourceInventory"
    }

    fn description(&self) -> &'static str {
        "List a page of eligible snapshot paths. Use next_offset to continue."
    }

    fn input_schema(&self) -> Value {
        json!({"type": "object", "properties": {
            "offset": {"type": "integer", "minimum": 0, "description": "Zero-based starting index"}
        }})
    }

    async fn call(&self, input: &Value, _scope: &ReadScope) -> Result<String, ToolError> {
        let total = self.paths.len();
        let start = input.get("offset").and_then(Value::as_u64).unwrap_or(0);
        let start = usize::try_from(start).unwrap_or(usize::MAX).min(total);
        let end = start.saturating_add(PAGE).min(total);
        let paths = serde_json::to_string(&self.paths[start..end])
            .map_err(|error| ToolError::ExecutionFailed(error.to_string()))?;
        let next = if end < total {
            end.to_string()
        } else {
            "null".to_owned()
        };
        // Keys in byte order, as the reference serializer wrote them.
        Ok(format!(
            r#"{{"next_offset":{next},"paths":{paths},"total":{total}}}"#
        ))
    }
}
