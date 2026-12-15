//! Golden tests: the refinement ledger, planner prompt and reuse keys of a
//! saved feedback attempt are reproduced byte for byte.
#![allow(clippy::unwrap_used, clippy::expect_used)]

mod common;

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

use amr::artifact::pretty_json;
use amr::artifact::record::{RecordStatus, WorkerRecord};
use amr::finding::judge::{judge, read_paths};
use amr::finding::order::sort_findings;
use amr::stage::batch::Batch;
use amr::stage::inventory::FileRecord;
use amr::stage::plan::SavedPlan;
use amr::stage::refine::ledger::{Ledger, LedgerInput, LedgerRecord};
use amr::stage::refine::{
    Investigation, REFINE_PROTOCOL, RefineConfig, planner_key, planner_prompt,
    planner_prompt_without_ledger, worker_key, worker_prompt,
};
use common::{read, result_of};
use serde_json::Value;

struct Expected {
    ledger: Vec<u8>,
    prompt: Vec<u8>,
    plan: Value,
}

/// The reuse keys of a feedback attempt: the planner key, then one key per
/// worker in order.
struct Keys {
    planner: String,
    workers: Vec<String>,
}

/// Rebuild the ledger and prompts of the feedback attempt `dir`, whose
/// snapshot copy is `root`, and check them against the saved files.
fn check(dir: &Path, root: &Path) {
    let keys = rebuild(dir, root, true);
    let plan: Value = read(&dir.join("refine-plan.json"));
    assert_eq!(keys.planner, plan["planner_key"].as_str().unwrap());
    for (key, worker) in keys.workers.iter().zip(plan["workers"].as_array().unwrap()) {
        assert_eq!(key, worker["key"].as_str().unwrap());
    }
}

/// Rebuild the ledger, prompts and reuse keys of `dir`. With `exact`, the
/// ledger and the planner prompt must equal the saved files.
fn rebuild(dir: &Path, root: &Path, exact: bool) -> Keys {
    let config: Value = read(&dir.join("config.json"));
    let saved_root = config["repo_root"].as_str().unwrap();
    let refine: RefineConfig = serde_json::from_value(config["refine"].clone()).unwrap();
    let map_model = config["map_model"].as_str().unwrap();
    let plan_turns = usize::try_from(config["plan_max_turns"].as_u64().unwrap()).unwrap();
    let map_turns = usize::try_from(config["map_max_turns"].as_u64().unwrap()).unwrap();
    let task = SavedPlan::read(&dir.join("plan.json")).unwrap().task;
    let expected = Expected {
        ledger: std::fs::read(dir.join("ledger.json")).unwrap(),
        prompt: std::fs::read(dir.join("refine-planner-prompt.txt")).unwrap(),
        plan: read(&dir.join("refine-plan.json")),
    };

    let files: Vec<FileRecord> = read(&dir.join("files.json"));
    let batches: Vec<Batch> = read(&dir.join("shards.json"));
    let mut files_read = BTreeSet::new();
    let mut unresolved = Vec::new();
    let mut findings = Vec::new();
    for batch in &batches {
        let record: WorkerRecord = read(&dir.join(format!("{}.json", batch.id)));
        let result = result_of(&record, saved_root, root);
        files_read.extend(read_paths(&result, root));
        let (judged, verdict) = judge(&result, batch.signals.len(), &batch.id, root, false);
        assert_eq!(verdict.status, record.status, "{}", batch.id);
        if verdict.status != RecordStatus::Complete {
            unresolved.push((batch.id.clone(), batch.files()));
        }
        findings.extend(judged);
    }
    sort_findings(&mut findings);
    let ledger = Ledger::build(&LedgerInput {
        eligible: files
            .iter()
            .filter(|file| file.status.is_eligible())
            .map(|file| file.path.as_path())
            .collect(),
        files_read: &files_read,
        unresolved,
        findings: &findings,
    });
    let text = ledger.render();
    let saved_root = Path::new(saved_root);
    let prompt = if refine.no_ledger {
        planner_prompt_without_ledger(&task, saved_root, refine.max_questions)
    } else {
        planner_prompt(&task, saved_root, &text, refine.max_questions)
    };
    let mut keys = Keys {
        planner: planner_key(&prompt, map_model, plan_turns, &refine),
        workers: Vec::new(),
    };
    let investigations: Vec<Investigation> =
        serde_json::from_value(expected.plan["investigations"].clone()).unwrap();
    let workers = expected.plan["workers"].as_array().unwrap();
    assert_eq!(workers.len(), investigations.len());
    for (index, (investigation, worker)) in investigations.iter().zip(workers).enumerate() {
        let shard_id = format!("refine-{index:04}");
        let reported = if refine.no_ledger {
            Vec::new()
        } else {
            ledger.reported_in(&investigation.start_files)
        };
        let prompt = worker_prompt(saved_root, &shard_id, &task, investigation, &reported);
        assert_eq!(worker["shard_id"], shard_id.as_str());
        assert_eq!(worker["already_reported"], reported.len());
        keys.workers.push(worker_key(&prompt, map_model, map_turns));
    }
    if !exact {
        return keys;
    }
    assert_eq!(
        String::from_utf8(pretty_json(&LedgerRecord::new(&ledger, &text)).unwrap()).unwrap(),
        String::from_utf8(expected.ledger).unwrap(),
        "ledger.json of {}",
        dir.display()
    );

    assert_eq!(
        prompt.as_bytes(),
        expected.prompt.as_slice(),
        "planner prompt"
    );
    keys
}

#[test]
fn feedback_attempt_should_reproduce_ledger_prompt_and_keys() {
    let dir = common::fixtures().join("amr-fb/runs/mapreduce-fb/realvuln-dvna-1/attempt-0");
    check(&dir, &common::snapshot());
}

/// Every saved feedback attempt under `AMR_HELDOUT_DIR` (read only).
#[test]
#[ignore = "needs AMR_HELDOUT_DIR with saved held-out runs"]
fn every_saved_feedback_attempt_should_reproduce_ledger_prompt_and_keys() {
    let Some(dir) = std::env::var_os("AMR_HELDOUT_DIR") else {
        panic!("set AMR_HELDOUT_DIR");
    };
    let mut dirs = Vec::new();
    collect(Path::new(&dir), 0, &mut dirs);
    dirs.sort();
    let mut failed = Vec::new();
    let mut other_protocol = Vec::new();
    for dir in &dirs {
        let config: Value = read(&dir.join("config.json"));
        // An earlier binary wrote another protocol number into the ledger.
        if config["refine_protocol"] != REFINE_PROTOCOL {
            other_protocol.push(dir.display().to_string());
            continue;
        }
        let root = PathBuf::from(config["repo_root"].as_str().unwrap())
            .canonicalize()
            .unwrap();
        if std::panic::catch_unwind(|| check(dir, &root)).is_err() {
            failed.push(dir.display().to_string());
        }
    }
    eprintln!(
        "checked {} feedback attempts; skipped {} with another refine protocol:\n{}",
        dirs.len() - other_protocol.len(),
        other_protocol.len(),
        other_protocol.join("\n")
    );
    assert!(!dirs.is_empty());
    assert!(failed.is_empty(), "differences in:\n{}", failed.join("\n"));
}

/// Give the feedback attempts of a copy made for the replay sweep
/// (`AMR_HELDOUT_COPY`) the reuse keys of their new location. The keys hash
/// the scan root, so a resumed attempt reuses nothing in a copy otherwise.
/// The saved keys are checked in place by the test above.
#[test]
#[ignore = "rewrites the copy under AMR_HELDOUT_COPY"]
fn rekey_copied_feedback_attempts() {
    let Some(dir) = std::env::var_os("AMR_HELDOUT_COPY") else {
        panic!("set AMR_HELDOUT_COPY");
    };
    let mut dirs = Vec::new();
    collect(Path::new(&dir), 0, &mut dirs);
    let mut rekeyed = 0;
    for dir in &dirs {
        let config: Value = read(&dir.join("config.json"));
        if config["refine_protocol"] != REFINE_PROTOCOL {
            continue;
        }
        let root = PathBuf::from(config["repo_root"].as_str().unwrap())
            .canonicalize()
            .unwrap();
        let keys = rebuild(dir, &root, false);
        let path = dir.join("refine-plan.json");
        let plan: Value = read(&path);
        let mut text = std::fs::read_to_string(&path).unwrap();
        let mut replace = |old: &Value, new: &str| {
            let old = old.as_str().unwrap();
            assert_eq!(text.matches(old).count(), 1, "{}", path.display());
            text = text.replace(old, new);
        };
        replace(&plan["planner_key"], &keys.planner);
        for (worker, key) in plan["workers"]
            .as_array()
            .unwrap()
            .iter()
            .zip(&keys.workers)
        {
            replace(&worker["key"], key);
        }
        std::fs::write(&path, text).unwrap();
        rekeyed += 1;
    }
    eprintln!("rekeyed {rekeyed} copied feedback attempts");
    assert!(rekeyed > 0);
}

fn collect(dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    if depth > 6 || dir.file_name().is_some_and(|name| name == "snapshots") {
        return;
    }
    if [
        "ledger.json",
        "refine-plan.json",
        "refine-planner-prompt.txt",
    ]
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
            collect(&entry.path(), depth + 1, out);
        }
    }
}
