//! Tool set behavior: schema order, result order, the gate, the search
//! fallback and Glob order.
#![cfg(unix)]
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, UNIX_EPOCH};

use amr::provider::ToolCall;
use amr::tool::{ReadScope, Ripgrep, ToolOutput, ToolSet};
use serde_json::{Value, json};

/// `base/repo` with a source file, hidden files and links out of it.
fn repo(base: &Path) -> PathBuf {
    let root = base.join("repo");
    let outside = base.join("outside");
    std::fs::create_dir_all(root.join("src")).unwrap();
    std::fs::create_dir_all(root.join(".git")).unwrap();
    std::fs::create_dir_all(&outside).unwrap();
    std::fs::write(root.join("src/a.py"), "token = 'sk-OK'\nprint(token)\n").unwrap();
    std::fs::write(root.join("src/b.py"), "pass\n").unwrap();
    std::fs::write(root.join(".env"), "SECRET=sk-LEAK\n").unwrap();
    std::fs::write(root.join(".git/config"), "token=sk-LEAK\n").unwrap();
    std::fs::write(outside.join("secret.txt"), "sk-LEAK\n").unwrap();
    symlink("../outside", root.join("out_dir")).unwrap();
    symlink("../outside/secret.txt", root.join("out_file")).unwrap();
    symlink("nowhere", root.join("dangling")).unwrap();
    std::fs::canonicalize(root).unwrap()
}

fn call(id: &str, name: &str, input: Value) -> ToolCall {
    ToolCall {
        id: id.into(),
        name: name.into(),
        input,
    }
}

async fn run(set: &ToolSet, name: &str, input: Value) -> ToolOutput {
    let mut results = set.execute(&[call("c", name, input)]).await;
    results.pop().unwrap().2
}

fn worker(root: &Path) -> ToolSet {
    ToolSet::worker(
        ReadScope::new(root).unwrap(),
        Ripgrep::detect().map(|rg| rg.path),
    )
}

#[test]
fn schemas_should_follow_registration_order() {
    let base = tempfile::tempdir().unwrap();
    let root = repo(base.path());
    let names = |set: &ToolSet| -> Vec<String> {
        set.schemas()
            .into_iter()
            .map(|schema| schema.name)
            .collect()
    };
    assert_eq!(names(&worker(&root)), ["FileRead", "Grep", "Glob"]);
    let planner = ToolSet::with_inventory(
        ReadScope::new(&root).unwrap(),
        None,
        Arc::from(vec![PathBuf::from("src/a.py")]),
    );
    assert_eq!(
        names(&planner),
        ["FileRead", "Grep", "Glob", "SourceInventory"]
    );
    assert_eq!(planner.root(), root);
}

#[tokio::test]
async fn execute_should_list_known_calls_in_order_then_unknown_calls() {
    let base = tempfile::tempdir().unwrap();
    let root = repo(base.path());
    let set = ToolSet::with_inventory(
        ReadScope::new(&root).unwrap(),
        None,
        Arc::from(vec![PathBuf::from("src/a.py")]),
    );
    let results = set
        .execute(&[
            call("1", "Bash", json!({"command": "id"})),
            call("2", "FileRead", json!({"file_path": "src/b.py"})),
            call("3", "Write", json!({})),
            call("4", "SourceInventory", Value::Null),
            call("5", "FileRead", json!("src/a.py")),
            call("6", "Grep", json!({"path": "/etc"})),
        ])
        .await;
    let summary: Vec<(&str, &str, &str, bool)> = results
        .iter()
        .map(|(id, name, output)| {
            (
                id.as_str(),
                name.as_str(),
                output.content.as_str(),
                output.is_error,
            )
        })
        .collect();
    assert_eq!(
        summary,
        [
            ("2", "FileRead", "1\tpass\n", false),
            (
                "4",
                "SourceInventory",
                r#"{"next_offset":null,"paths":["src/a.py"],"total":1}"#,
                false
            ),
            ("5", "FileRead", "Invalid input: file_path required", true),
            (
                "6",
                "Grep",
                "Permission denied: read outside the scan scope is not allowed: /etc",
                true
            ),
            ("1", "Bash", "Tool 'Bash' not found", true),
            ("3", "Write", "Tool 'Write' not found", true),
        ]
    );
}

#[tokio::test]
async fn file_read_should_deny_links_out_and_hidden_files() {
    let base = tempfile::tempdir().unwrap();
    let root = repo(base.path());
    let set = worker(&root);
    for path in ["out_file", "out_dir/secret.txt", ".env", ".git/config"] {
        let output = run(&set, "FileRead", json!({"file_path": path})).await;
        assert_eq!(
            output.content,
            format!("Permission denied: read outside the scan scope is not allowed: {path}")
        );
    }
    for path in ["dangling", "src", "missing.py"] {
        let output = run(&set, "FileRead", json!({"file_path": path})).await;
        assert_eq!(
            output.content,
            "Invalid input: FileRead requires a regular source file"
        );
    }
}

/// The searches resolve relative paths against the root, not the process
/// working directory, which is the crate directory here.
#[tokio::test]
async fn grep_should_search_relative_paths_under_the_root() {
    let base = tempfile::tempdir().unwrap();
    let root = repo(base.path());
    let set = worker(&root);
    let output = run(&set, "Grep", json!({"pattern": "sk-", "path": "src"})).await;
    assert_eq!(output.content, "Found 1 matching files:\nsrc/a.py");
    let output = run(
        &set,
        "Grep",
        json!({"pattern": "sk-", "glob": ".env*", "output_mode": "content"}),
    )
    .await;
    assert_eq!(
        output.content,
        "Found 0 matches across 0 files:\nNo matches found."
    );
    let output = run(&set, "Grep", json!({"pattern": "sk-", "path": "dangling"})).await;
    assert_eq!(output.content, "Found 0 matching files:\nNo matches found.");
    let output = run(&set, "Grep", json!({"pattern": "sk-", "path": "out_dir"})).await;
    assert!(output.is_error);
}

#[tokio::test]
async fn grep_should_fall_back_to_grep_without_rg() {
    let base = tempfile::tempdir().unwrap();
    let root = repo(base.path());
    for rg in [None, Some(base.path().join("no-such-rg"))] {
        let set = ToolSet::worker(ReadScope::new(&root).unwrap(), rg);
        let output = run(&set, "Grep", json!({"pattern": "sk-", "path": "src"})).await;
        assert_eq!(output.content, "Found 1 matching files:\nsrc/a.py");
        let output = run(
            &set,
            "Grep",
            json!({"pattern": "sk-", "glob": ".env*", "output_mode": "content"}),
        )
        .await;
        assert!(!output.content.contains("LEAK"), "{}", output.content);
    }
}

#[tokio::test]
async fn glob_should_list_scope_files_newest_first_with_a_path_tie_break() {
    let base = tempfile::tempdir().unwrap();
    let root = repo(base.path());
    std::fs::write(root.join("src/c.py"), "pass\n").unwrap();
    let set_time = |name: &str, seconds: u64| {
        std::fs::File::options()
            .write(true)
            .open(root.join(name))
            .unwrap()
            .set_modified(UNIX_EPOCH + Duration::from_secs(seconds))
            .unwrap();
    };
    set_time("src/a.py", 100);
    set_time("src/b.py", 100);
    set_time("src/c.py", 200);
    let set = worker(&root);
    let output = run(&set, "Glob", json!({"pattern": "**/*"})).await;
    let root_text = root.display();
    assert_eq!(
        output.content,
        format!("Found 3 files:\n{root_text}/src/c.py\n{root_text}/src/a.py\n{root_text}/src/b.py")
    );
    let output = run(&set, "Glob", json!({"pattern": "*.py", "path": "src"})).await;
    assert_eq!(
        output.content,
        "Found 3 files:\nsrc/c.py\nsrc/a.py\nsrc/b.py"
    );
    let output = run(&set, "Glob", json!({"pattern": "*", "path": "out_dir"})).await;
    assert!(output.is_error);
}

#[test]
fn ripgrep_should_report_its_version_when_present() {
    if let Some(rg) = Ripgrep::detect() {
        assert!(rg.path.is_absolute());
        assert!(rg.version.unwrap().starts_with("ripgrep "));
    }
}
