//! Tool outputs on the dvna snapshot against outputs captured from the
//! reference implementation (`fixtures/tools`).
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, UNIX_EPOCH};

use amr::provider::ToolCall;
use amr::stage::inventory;
use amr::tool::{ReadScope, Ripgrep, ToolSet};
use serde_json::Value;

fn fixture(name: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/fixtures")
        .join(name)
}

fn read_json(path: &Path) -> Value {
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

fn copy_tree(src: &Path, dst: &Path, rel: &Path, files: &mut Vec<PathBuf>) {
    std::fs::create_dir_all(dst.join(rel)).unwrap();
    for entry in std::fs::read_dir(src.join(rel)).unwrap() {
        let entry = entry.unwrap();
        let child = rel.join(entry.file_name());
        let kind = entry.file_type().unwrap();
        if kind.is_dir() {
            copy_tree(src, dst, &child, files);
        } else {
            assert!(kind.is_file(), "unexpected entry {}", child.display());
            std::fs::copy(src.join(&child), dst.join(&child)).unwrap();
            files.push(child);
        }
    }
}

/// The capture procedure: a copy named `realvuln-dvna` whose files have
/// distinct modification times, ordered by the reversed path bytes so that
/// time order differs from path order.
fn snapshot_copy(dir: &Path) -> PathBuf {
    let snapshot = dir.join("realvuln-dvna");
    let mut files = Vec::new();
    copy_tree(
        &fixture("heldout/amr/snapshots/realvuln-dvna"),
        &snapshot,
        Path::new(""),
        &mut files,
    );
    let mut keyed: Vec<(Vec<u8>, &PathBuf)> = files
        .iter()
        .map(|path| {
            let mut key = path.to_string_lossy().as_bytes().to_vec();
            key.reverse();
            (key, path)
        })
        .collect();
    keyed.sort();
    for (rank, (_, path)) in keyed.iter().enumerate() {
        let time = UNIX_EPOCH + Duration::from_secs(1_600_000_000 + rank as u64 * 60);
        std::fs::File::options()
            .write(true)
            .open(snapshot.join(path))
            .unwrap()
            .set_modified(time)
            .unwrap();
    }
    std::fs::canonicalize(snapshot).unwrap()
}

fn substitute(value: &Value, root: &str) -> Value {
    match value {
        Value::String(text) => Value::String(text.replace("{ROOT}", root)),
        Value::Object(map) => Value::Object(
            map.iter()
                .map(|(key, value)| (key.clone(), substitute(value, root)))
                .collect(),
        ),
        Value::Array(items) => Value::Array(items.iter().map(|v| substitute(v, root)).collect()),
        other => other.clone(),
    }
}

/// The "Found" header line when there is one (count output has none), then
/// the other lines in sorted order: `rg` searches a directory with several
/// threads, so the file order varies between runs.
fn unordered(text: &str) -> (Option<&str>, Vec<&str>) {
    let mut lines: Vec<&str> = text.lines().collect();
    let has_header = lines.first().is_some_and(|line| line.starts_with("Found "));
    let header = has_header.then(|| lines.remove(0));
    lines.sort_unstable();
    (header, lines)
}

fn tool_set(root: &Path) -> ToolSet {
    let rg = Ripgrep::detect().expect("the golden test needs rg on PATH");
    let eligible: Arc<[PathBuf]> = inventory::scan(root, &[])
        .unwrap()
        .eligible()
        .map(Path::to_path_buf)
        .collect();
    ToolSet::with_inventory(ReadScope::new(root).unwrap(), Some(rg.path), eligible)
}

#[test]
fn schemas_should_match_the_reference_request() {
    let dir = tempfile::tempdir().unwrap();
    let root = snapshot_copy(dir.path());
    let expected = read_json(&fixture("tools/schemas.json"));
    let expected = expected.as_array().unwrap();
    let schemas = tool_set(&root).schemas();
    assert_eq!(schemas.len(), expected.len());
    for (schema, expected) in schemas.iter().zip(expected) {
        assert_eq!(schema.name, expected["name"]);
        assert_eq!(schema.description, expected["description"]);
        assert_eq!(schema.input_schema, expected["input_schema"]);
        assert_eq!(
            serde_json::to_string(&schema.input_schema).unwrap(),
            expected["input_schema_text"].as_str().unwrap(),
            "{}",
            schema.name
        );
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn outputs_should_match_the_reference_byte_for_byte() {
    let dir = tempfile::tempdir().unwrap();
    let root = snapshot_copy(dir.path());
    let root_text = root.to_string_lossy().into_owned();
    let inputs = read_json(&fixture("tools/inputs.json"));
    let inputs = inputs.as_array().unwrap();
    let calls: Vec<ToolCall> = inputs
        .iter()
        .map(|item| ToolCall {
            id: item["id"].as_str().unwrap().to_owned(),
            name: item["name"].as_str().unwrap().to_owned(),
            input: substitute(&item["input"], &root_text),
        })
        .collect();

    let results = tool_set(&root).execute(&calls).await;

    let expected = read_json(&fixture("tools/expected.json"));
    let expected = expected.as_array().unwrap();
    let ids: Vec<&str> = results.iter().map(|(id, _, _)| id.as_str()).collect();
    let expected_ids: Vec<&str> = expected.iter().map(|e| e["id"].as_str().unwrap()).collect();
    assert_eq!(ids, expected_ids, "result order");
    let mut failures = Vec::new();
    for ((id, name, output), expected) in results.iter().zip(expected) {
        assert_eq!(name, expected["name"].as_str().unwrap());
        let content = expected["content"]
            .as_str()
            .unwrap()
            .replace("{ROOT}", &root_text)
            .replace("{ROOT_LEN+5}", &(root_text.len() + 5).to_string());
        let is_unordered = inputs
            .iter()
            .any(|item| item["id"] == id.as_str() && item["unordered"] == true);
        let same = if is_unordered {
            unordered(&output.content) == unordered(&content)
        } else {
            output.content == content
        };
        if !same || output.is_error != expected["is_error"].as_bool().unwrap() {
            failures.push(format!(
                "{id}: expected ({}) {content:?}\n   got ({}) {:?}",
                expected["is_error"], output.is_error, output.content
            ));
        }
    }
    assert!(failures.is_empty(), "{}", failures.join("\n"));
}
