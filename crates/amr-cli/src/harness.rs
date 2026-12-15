//! `harness.json`: what ran the workers of an attempt.

use serde_json::{Value, json};

/// The tools of an in-process worker, as the saved runs name them.
const WORKER_TOOLS: [&str; 3] = ["FileRead", "Grep", "Glob"];

/// The manifest of an in-process scan. The saved keys keep their values;
/// `build` is new and names the binary that really ran.
pub fn manifest(model: &str, map_model: &str, rg_version: Option<&str>) -> Value {
    json!({
        "agent_code_version": amr::scan::config::AGENT_VERSION,
        "build": {
            "commit": env!("AMR_BUILD_COMMIT"),
            "rg_version": rg_version,
            "version": env!("CARGO_PKG_VERSION"),
        },
        "map_model": map_model,
        "model": model,
        "preset": Value::Null,
        "worker": {
            "kind": "agent-code",
            "tools": WORKER_TOOLS,
        },
        "worker_access": "read",
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifest_should_keep_the_saved_keys_in_order() {
        let text = serde_json::to_string_pretty(&manifest("m", "mm", None)).unwrap_or_default();
        let saved = [
            "\"agent_code_version\": \"0.30.0\"",
            "\"map_model\": \"mm\"",
            "\"model\": \"m\"",
            "\"preset\": null",
            "\"kind\": \"agent-code\"",
            "\"worker_access\": \"read\"",
        ];
        let mut from = 0;
        for key in saved {
            let at = text[from..].find(key).map(|at| at + from);
            assert!(at.is_some(), "{key} in {text}");
            from = at.unwrap_or_default();
        }
    }
}
