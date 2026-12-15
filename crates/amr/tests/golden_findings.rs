//! Golden tests: judging the saved worker answers, deduplication, IDs and the
//! reducer decisions reproduce the saved findings byte for byte.
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::path::{Path, PathBuf};

mod common;

use amr::artifact::pretty_json;
use amr::artifact::record::{RecordStatus, WorkerRecord};
use amr::finding::Finding;
use amr::finding::judge::judge;
use amr::finding::order::{assign_ids, dedup_findings, merge_stages, prioritize, sort_findings};
use amr::stage::batch::Batch;
use amr::stage::reduce::{Decision, overlap_groups};
use common::{fixtures, read, result_of, snapshot};
use serde_json::Value;

struct Attempt {
    dir: PathBuf,
    saved_root: String,
}

impl Attempt {
    fn new(relative: &str) -> Self {
        let dir = fixtures().join(relative);
        let config: Value = read(&dir.join("config.json"));
        let saved_root = config["repo_root"].as_str().unwrap().to_owned();
        Self { dir, saved_root }
    }

    /// Judge the records `prefix-NNNN.json` of the given assignments and check
    /// each verdict against its record.
    fn judge_records(&self, ids: &[(String, usize)], ignore_unknown: bool) -> Vec<Finding> {
        self.judge_records_in(&snapshot(), ids, ignore_unknown)
    }

    fn judge_records_in(
        &self,
        root: &Path,
        ids: &[(String, usize)],
        ignore_unknown: bool,
    ) -> Vec<Finding> {
        let root = root.to_path_buf();
        let mut findings = Vec::new();
        for (id, expected) in ids {
            let record: WorkerRecord = read(&self.dir.join(format!("{id}.json")));
            if record.status == RecordStatus::Skipped {
                continue;
            }
            let result = result_of(&record, &self.saved_root, &root);
            let (judged, verdict) = judge(&result, *expected, id, &root, ignore_unknown);
            let mut status = verdict.status;
            if ignore_unknown
                && status != RecordStatus::Complete
                && !verdict.outcome.is_infrastructure()
            {
                status = RecordStatus::Settled;
            }
            assert_eq!(
                (
                    status,
                    verdict.outcome,
                    &verdict.unresolved_candidates,
                    verdict.invalid_findings
                ),
                (
                    record.status,
                    record.outcome,
                    &record.unresolved_candidates,
                    record.invalid_findings
                ),
                "verdict of {id} in {}",
                self.dir.display()
            );
            findings.extend(judged);
        }
        findings
    }

    fn shards(&self) -> Vec<(String, usize)> {
        let batches: Vec<Batch> = read(&self.dir.join("shards.json"));
        batches
            .into_iter()
            .map(|batch| (batch.id, batch.signals.len()))
            .collect()
    }

    fn records(&self, prefix: &str) -> Vec<String> {
        let mut names: Vec<String> = std::fs::read_dir(&self.dir)
            .unwrap()
            .filter_map(|entry| entry.ok()?.file_name().into_string().ok())
            .filter(|name| {
                name.strip_prefix(prefix)
                    .and_then(|rest| rest.strip_suffix(".json"))
                    .is_some_and(|number| number.chars().all(|c| c.is_ascii_digit()))
            })
            .map(|name| name.trim_end_matches(".json").to_owned())
            .collect();
        names.sort();
        names
    }

    fn assert_map_findings(&self, findings: Vec<Finding>) -> Vec<Finding> {
        let mut deduped = dedup_findings(findings);
        for (index, finding) in deduped.iter_mut().enumerate() {
            finding.id = format!("f-{index:04}");
        }
        assert_eq!(
            String::from_utf8(pretty_json(&deduped).unwrap()).unwrap(),
            std::fs::read_to_string(self.dir.join("map-findings.json")).unwrap(),
            "map-findings.json of {}",
            self.dir.display()
        );
        deduped
    }

    fn assert_reduced(&self, map_findings: &[Finding]) {
        let groups = overlap_groups(map_findings);
        let names = self.records("reduce-");
        assert_eq!(
            groups.len(),
            names.len(),
            "reduce groups of {}",
            self.dir.display()
        );
        let mut findings = Vec::new();
        for (group, name) in groups.into_iter().zip(&names) {
            let record: WorkerRecord = read(&self.dir.join(format!("{name}.json")));
            let decision = record
                .response
                .as_deref()
                .and_then(|text| Decision::parse(text, group, false));
            assert_eq!(
                decision.is_some(),
                record.status == RecordStatus::Complete,
                "{name}"
            );
            match decision {
                Some(decision) => findings.extend(decision.apply(group)),
                None => findings.extend_from_slice(group),
            }
        }
        assign_ids(&mut findings);
        prioritize(&mut findings);
        let report: Value = read(&self.dir.join("report.json"));
        // `Value` maps sort their keys, so the report side is compared as a
        // value; field order is fixed by the `Finding` declaration.
        assert_eq!(
            serde_json::to_value(&findings).unwrap(),
            report["findings"],
            "report findings of {}",
            self.dir.display()
        );
    }
}

#[test]
fn baseline_attempts_should_reproduce_map_and_report_findings() {
    for relative in [
        "amr/runs/mapreduce/realvuln-dvna-1/attempt-1",
        "amr/runs/mapreduce/realvuln-dvna-1/attempt-2",
    ] {
        let attempt = Attempt::new(relative);
        let mut findings = attempt.judge_records(&attempt.shards(), false);
        sort_findings(&mut findings);
        let map_findings = attempt.assert_map_findings(findings);
        attempt.assert_reduced(&map_findings);
    }
}

#[test]
fn feedback_attempt_should_reproduce_map_and_report_findings() {
    let attempt = Attempt::new("amr-fb/runs/mapreduce-fb/realvuln-dvna-1/attempt-0");
    let mut first = attempt.judge_records(&attempt.shards(), false);
    sort_findings(&mut first);
    let refine: Vec<(String, usize)> = attempt
        .records("refine-")
        .into_iter()
        .map(|name| (name, 1))
        .collect();
    let mut second = attempt.judge_records(&refine, true);
    sort_findings(&mut second);
    let merged = if second.is_empty() {
        first
    } else {
        merge_stages(second, first)
    };
    let map_findings = attempt.assert_map_findings(merged);
    attempt.assert_reduced(&map_findings);
}

/// Every saved pipeline attempt under `AMR_HELDOUT_DIR` (read only) whose
/// reducer and second pass this build supports. Run with
/// `AMR_HELDOUT_DIR=/path/to/heldout cargo test --test golden_findings -- --ignored`.
#[test]
#[ignore = "needs AMR_HELDOUT_DIR with saved held-out runs"]
fn every_saved_attempt_should_reproduce_map_and_report_findings() {
    let Some(dir) = std::env::var_os("AMR_HELDOUT_DIR") else {
        panic!("set AMR_HELDOUT_DIR");
    };
    let mut dirs = Vec::new();
    collect(Path::new(&dir), 0, &mut dirs);
    dirs.sort();
    let mut checked = 0;
    let mut skipped = Vec::new();
    for dir in dirs {
        let config: Value = read(&dir.join("config.json"));
        if config.get("escalate").is_some() || config["reduce_dedup_only"] == true {
            skipped.push(dir);
            continue;
        }
        let saved_root = config["repo_root"].as_str().unwrap().to_owned();
        let attempt = Attempt { dir, saved_root };
        let root = PathBuf::from(&attempt.saved_root).canonicalize().unwrap();
        let mut first = attempt.judge_records_in(&root, &attempt.shards(), false);
        sort_findings(&mut first);
        let refine: Vec<(String, usize)> = attempt
            .records("refine-")
            .into_iter()
            .map(|name| (name, 1))
            .collect();
        let mut second = attempt.judge_records_in(&root, &refine, true);
        sort_findings(&mut second);
        let merged = if second.is_empty() {
            first
        } else {
            merge_stages(second, first)
        };
        let map_findings = attempt.assert_map_findings(merged);
        if config["reduce_deterministic"] == true {
            let mut findings = amr::finding::order::dedup_anchored(map_findings);
            assign_ids(&mut findings);
            prioritize(&mut findings);
            let report: Value = read(&attempt.dir.join("report.json"));
            assert_eq!(serde_json::to_value(&findings).unwrap(), report["findings"]);
        } else {
            attempt.assert_reduced(&map_findings);
        }
        checked += 1;
    }
    eprintln!(
        "checked {checked} attempts; skipped {} (escalation or dedup-only):",
        skipped.len()
    );
    for dir in skipped {
        eprintln!("  {}", dir.display());
    }
    assert!(checked > 0);
}

fn collect(dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    if depth > 6 || dir.file_name().is_some_and(|name| name == "snapshots") {
        return;
    }
    if [
        "map-findings.json",
        "report.json",
        "shards.json",
        "config.json",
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
