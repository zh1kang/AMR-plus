//! Golden tests: the pure stages reproduce the artifacts of saved held-out
//! runs byte for byte.
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::path::{Path, PathBuf};

use amr::artifact::pretty_json;
use amr::digest::sha256_hex;
use amr::stage::batch::bounded_batches;
use amr::stage::inventory;
use amr::stage::plan::SavedPlan;

/// Batch size of the held-out protocol.
const HELDOUT_BATCH_SIZE: usize = 10;

fn fixtures() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/heldout")
}

fn snapshot() -> PathBuf {
    fixtures()
        .join("amr/snapshots/realvuln-dvna")
        .canonicalize()
        .unwrap()
}

/// Attempts that ran selection and batching from a saved or generated plan.
fn attempts() -> Vec<PathBuf> {
    let runs = fixtures();
    vec![
        runs.join("amr/runs/mapreduce/realvuln-dvna-1/attempt-1"),
        runs.join("amr/runs/mapreduce/realvuln-dvna-1/attempt-2"),
        runs.join("amr-fb/runs/mapreduce-fb/realvuln-dvna-1/attempt-0"),
    ]
}

fn report_plan_sha(attempt: &Path) -> String {
    let report: serde_json::Value =
        serde_json::from_slice(&std::fs::read(attempt.join("report.json")).unwrap()).unwrap();
    report["execution"]["plan_sha256"]
        .as_str()
        .unwrap()
        .to_owned()
}

#[test]
fn inventory_should_reproduce_the_saved_snapshot_hash() {
    let inventory = inventory::scan(&snapshot(), &[]).unwrap();
    for attempt in attempts() {
        let plan = SavedPlan::read(&attempt.join("plan.json")).unwrap();
        assert_eq!(
            inventory.snapshot,
            plan.snapshot_sha256,
            "{}",
            attempt.display()
        );
    }
}

#[test]
fn saved_plan_should_round_trip_to_the_same_bytes_and_hash() {
    for attempt in attempts() {
        let path = attempt.join("plan.json");
        let saved = std::fs::read(&path).unwrap();
        let plan = SavedPlan::read(&path).unwrap();
        assert_eq!(plan.to_bytes(), saved, "{}", attempt.display());
        assert_eq!(sha256_hex(&saved), report_plan_sha(&attempt));
    }
}

#[test]
fn selection_and_batching_should_reproduce_files_and_shards() {
    let root = snapshot();
    for attempt in attempts() {
        let plan = SavedPlan::read(&attempt.join("plan.json")).unwrap();
        let selectors = plan.validate(&plan.snapshot_sha256).unwrap();
        let inventory = inventory::scan(&root, &selectors).unwrap();
        assert_eq!(inventory.snapshot, plan.snapshot_sha256);

        let files = pretty_json(&inventory.files).unwrap();
        assert_eq!(
            String::from_utf8(files).unwrap(),
            std::fs::read_to_string(attempt.join("files.json")).unwrap(),
            "files.json of {}",
            attempt.display()
        );

        let shards = pretty_json(&bounded_batches(&inventory.signals, HELDOUT_BATCH_SIZE)).unwrap();
        assert_eq!(
            String::from_utf8(shards).unwrap(),
            std::fs::read_to_string(attempt.join("shards.json")).unwrap(),
            "shards.json of {}",
            attempt.display()
        );
    }
}

/// Every saved attempt under `AMR_HELDOUT_DIR` (read only). Run with
/// `AMR_HELDOUT_DIR=/path/to/heldout cargo test --test golden_stages -- --ignored`.
#[test]
#[ignore = "needs AMR_HELDOUT_DIR with saved held-out runs"]
fn every_saved_attempt_should_reproduce_files_and_shards() {
    let Some(dir) = std::env::var_os("AMR_HELDOUT_DIR") else {
        panic!("set AMR_HELDOUT_DIR");
    };
    let mut attempts = Vec::new();
    collect_attempts(Path::new(&dir), 0, &mut attempts);
    attempts.sort();
    let mut checked = 0;
    let mut differences = Vec::new();
    for attempt in &attempts {
        let config: serde_json::Value =
            serde_json::from_slice(&std::fs::read(attempt.join("config.json")).unwrap()).unwrap();
        let root = PathBuf::from(config["repo_root"].as_str().unwrap());
        let Ok(root) = root.canonicalize() else {
            differences.push(format!("{}: snapshot missing", attempt.display()));
            continue;
        };
        let plan_bytes = std::fs::read(attempt.join("plan.json")).unwrap();
        let plan = SavedPlan::read(&attempt.join("plan.json")).unwrap();
        if plan.to_bytes() != plan_bytes {
            differences.push(format!("{}: plan.json bytes", attempt.display()));
        }
        let selectors = plan.validate(&plan.snapshot_sha256).unwrap();
        let inventory = inventory::scan(&root, &selectors).unwrap();
        if inventory.snapshot != plan.snapshot_sha256 {
            differences.push(format!("{}: snapshot hash", attempt.display()));
        }
        let files = pretty_json(&inventory.files).unwrap();
        if files != std::fs::read(attempt.join("files.json")).unwrap() {
            differences.push(format!("{}: files.json", attempt.display()));
        }
        let batch_size = config["batch_size"].as_u64().unwrap();
        let batch_size = usize::try_from(batch_size).unwrap();
        let shards = pretty_json(&bounded_batches(&inventory.signals, batch_size)).unwrap();
        if shards != std::fs::read(attempt.join("shards.json")).unwrap() {
            differences.push(format!("{}: shards.json", attempt.display()));
        }
        checked += 1;
    }
    eprintln!("checked {checked} attempts");
    assert!(checked > 0, "no attempts found");
    assert!(differences.is_empty(), "{}", differences.join("\n"));
}

/// Attempt directories with a plan, a file list and a shard list.
fn collect_attempts(dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    if depth > 6 || dir.file_name().is_some_and(|name| name == "snapshots") {
        return;
    }
    if ["plan.json", "files.json", "shards.json", "config.json"]
        .iter()
        .all(|name| dir.join(name).is_file())
    {
        out.push(dir.to_path_buf());
        return;
    }
    let Ok(entries) = std::fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            collect_attempts(&entry.path(), depth + 1, out);
        }
    }
}
