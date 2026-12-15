//! Replay tests: the whole pipeline runs on a saved attempt, with a worker
//! that returns the saved answer of each assignment, and every artifact is
//! compared with the saved one.
#![allow(clippy::unwrap_used, clippy::expect_used)]

mod common;

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use amr::artifact::record::{WorkerOutcome, WorkerRecord, WorkerRun};
use amr::error::WorkerError;
use amr::finding::Finding;
use amr::provider::Usage;
use amr::provider::pricing::cost_usd;
use amr::scan::config::{ScanArgs, ScanSettings};
use amr::stage::plan::{Preambles, SavedPlan};
use amr::stage::reduce::{Reducer, overlap_groups, reduce_prompt};
use amr::stage::refine::{PLANNER_WRAP_UP_PROMPT, RefineConfig};
use amr::worker::run::WorkerProfile;
use amr::worker::{Tools, Worker};
use serde_json::Value;

/// Where the saved runs happened.
const SAVED_PREFIX: &str = "/Users/caleb/amrpp-runs/heldout";

/// Maps the saved location of runs and snapshots to where they are now.
#[derive(Clone)]
struct Paths {
    saved: String,
    now: String,
}

impl Paths {
    fn to_now(&self, text: &str) -> String {
        text.replace(&self.saved, &self.now)
    }

    fn path(&self, saved: &str) -> PathBuf {
        PathBuf::from(self.to_now(saved))
    }
}

/// Answers each assignment with the saved record of the attempt.
struct Replay {
    dir: PathBuf,
    paths: Paths,
    model: String,
    reduce: BTreeMap<String, String>,
    planner_calls: Mutex<usize>,
    refine_planner_calls: Mutex<usize>,
    missing: Mutex<Vec<String>>,
}

impl Replay {
    fn new(dir: &Path, paths: &Paths, model: &str, settings: &ScanSettings) -> Self {
        let mut reduce = BTreeMap::new();
        if let Ok(bytes) = std::fs::read(dir.join("map-findings.json")) {
            let findings: Vec<Finding> = serde_json::from_slice(&bytes).unwrap();
            let task = SavedPlan::read(&dir.join("plan.json")).unwrap().task;
            let preamble = Preambles::for_task(&task).reduce;
            let dedup_only = settings.reducer == Reducer::DedupOnly;
            // Map findings hold paths relative to the root; no mapping needed.
            for (index, group) in overlap_groups(&findings).into_iter().enumerate() {
                reduce.insert(
                    reduce_prompt(&preamble, group, dedup_only),
                    format!("reduce-{index:04}"),
                );
            }
        }
        Self {
            dir: dir.to_path_buf(),
            paths: paths.clone(),
            model: model.to_owned(),
            reduce,
            planner_calls: Mutex::new(0),
            refine_planner_calls: Mutex::new(0),
            missing: Mutex::new(Vec::new()),
        }
    }

    fn name(&self, prompt: &str, profile: &WorkerProfile) -> String {
        let next = |calls: &Mutex<usize>| {
            let mut calls = calls.lock().unwrap();
            *calls += 1;
            *calls
        };
        if matches!(profile.tools, Tools::ReadWithInventory(_)) {
            return format!("plan-attempt-{}", next(&self.planner_calls));
        }
        if profile.turns.wrap_up == Some(PLANNER_WRAP_UP_PROMPT) {
            return format!("refine-plan-attempt-{}", next(&self.refine_planner_calls));
        }
        if profile.tools == Tools::None {
            return self
                .reduce
                .get(prompt)
                .cloned()
                .unwrap_or_else(|| "reduce-for-an-unknown-prompt".into());
        }
        let start = prompt.find("\nSHARD: ").expect("shard line") + 8;
        prompt[start..].lines().next().unwrap().to_owned()
    }

    /// The saved record as the run it records, with paths moved.
    fn result(&self, name: &str) -> Result<WorkerRun, WorkerError> {
        let path = self.dir.join(format!("{name}.json"));
        let record: WorkerRecord = common::read(&path);
        let usage = record.usage.unwrap_or_default();
        let run = record.checkpoint.clone().unwrap_or_else(|| {
            let usage = Usage {
                input_tokens: usage.input,
                output_tokens: usage.output,
                cache_read_tokens: usage.cached_input,
                cache_write_tokens: usage.cache_creation,
            };
            WorkerRun {
                cache_read_tokens: usage.cache_read_tokens,
                cache_write_tokens: usage.cache_write_tokens,
                continuations: record.continuations.clone().unwrap_or_default(),
                cost_usd: cost_usd(&self.model, &usage),
                elapsed_ms: record.elapsed_ms.unwrap_or_default(),
                execution_id: record.execution_id.clone().unwrap_or_default(),
                input_tokens: usage.input_tokens,
                output_tokens: usage.output_tokens,
                reads: record.reads.clone().unwrap_or_default(),
                text: record.response.clone().unwrap_or_default(),
                tool_call_count: record.tool_call_count.unwrap_or_default(),
                tool_calls: record.tool_calls.clone().unwrap_or_default(),
                turns_used: record.turns_used,
                wrap_up_ran: record.wrap_up_ran.unwrap_or_default(),
            }
        });
        let mut run: WorkerRun =
            serde_json::from_str(&self.paths.to_now(&serde_json::to_string(&run).unwrap()))
                .unwrap();
        // `serde_json` parses floats with a fast method that can miss the last
        // bit; the run held the exact value, so it is parsed exactly here.
        if record.checkpoint.is_some() {
            run.cost_usd = exact_cost(&std::fs::read_to_string(&path).unwrap());
        }
        match record.error {
            None => Ok(run),
            Some(reason) => Err(WorkerError {
                reason: reason.trim_start_matches("worker error: ").to_owned(),
                outcome: record.outcome,
                run: Box::new(run),
            }),
        }
    }
}

/// The checkpoint's `cost_usd`, parsed with correct rounding.
fn exact_cost(text: &str) -> f64 {
    let start = text.find("\"cost_usd\": ").unwrap() + "\"cost_usd\": ".len();
    let end = start + text[start..].find([',', '\n']).unwrap();
    text[start..end].parse().unwrap()
}

#[async_trait::async_trait]
impl Worker for Replay {
    async fn run(&self, prompt: &str, profile: WorkerProfile) -> Result<WorkerRun, WorkerError> {
        let name = self.name(prompt, &profile);
        if !self.dir.join(format!("{name}.json")).is_file() {
            self.missing.lock().unwrap().push(name.clone());
            return Err(WorkerError {
                reason: format!("no saved answer for {name}"),
                outcome: WorkerOutcome::Failed,
                run: Box::default(),
            });
        }
        let result = self.result(&name);
        // Real workers overlap: every worker of a stage starts before the
        // first one ends.
        tokio::task::yield_now().await;
        if let Some(meter) = &profile.meter {
            // The record keeps only the run's total, so it is reported as
            // its last request, after requests without usage.
            let run = result
                .as_ref()
                .map_or_else(|error| error.run.as_ref(), |run| run);
            for _ in 1..run.turns_used.unwrap_or(1).max(1) {
                meter.record(&Usage::default());
            }
            meter.record(&Usage {
                input_tokens: run.input_tokens,
                output_tokens: run.output_tokens,
                cache_read_tokens: run.cache_read_tokens,
                cache_write_tokens: run.cache_write_tokens,
            });
        }
        result
    }
}

/// The scan arguments the saved attempt `dir` ran with.
fn args_of(dir: &Path, paths: &Paths, artifacts: &Path) -> Option<ScanArgs> {
    let config: Value = common::read(&dir.join("config.json"));
    let unsupported = config.get("escalate").is_some()
        || config["single_agent"] == true
        || !config["worker"].is_null()
        || config
            .get("refine_protocol")
            .is_some_and(|protocol| protocol != 3);
    if unsupported {
        return None;
    }
    let text = |key: &str| config[key].as_str().map(str::to_owned);
    let number = |key: &str| usize::try_from(config[key].as_u64().unwrap()).unwrap();
    let (task, plan) = if config["mode"] == "generated" {
        let task = std::fs::read_to_string(dir.parent()?.join("task.txt")).ok()?;
        (Some(task), None)
    } else {
        let plan = dir.join("plan.json");
        (None, Some(plan).filter(|plan| plan.is_file())?.into())
    };
    let reducer = if config["reduce_deterministic"] == true {
        Reducer::Deterministic
    } else if config["reduce_dedup_only"] == true {
        Reducer::DedupOnly
    } else {
        Reducer::Agent
    };
    let refine: Option<RefineConfig> = config
        .get("refine")
        .map(|refine| serde_json::from_value(refine.clone()).unwrap());
    Some(ScanArgs {
        root: paths.path(&text("repo_root")?),
        artifacts: Some(artifacts.to_path_buf()),
        completion: true,
        task,
        plan,
        resume_from: text("resume_from").map(|dir| paths.path(&dir)),
        model: text("map_model")?,
        planner_model: None,
        map_model: text("map_model"),
        reduce_model: text("reduce_model"),
        planner_turns: number("plan_max_turns"),
        map_turns: number("map_max_turns"),
        reduce_turns: number("reduce_max_turns"),
        map_wrap_up: config["map_wrap_up"] == true,
        batch_size: number("batch_size"),
        max_concurrency: number("max_concurrency"),
        output_tokens: 65_536,
        reducer: Some(reducer),
        refine,
    })
}

/// Files whose bytes depend on more than the artifacts of the run.
const NOT_COMPARED: [&str; 2] = ["budget.json", "harness.json"];

/// Replay the saved attempt `dir` and return the differences.
async fn replay(dir: &Path, paths: &Paths, mask_keys: bool) -> Option<Vec<String>> {
    let temp = tempfile::tempdir().unwrap();
    let artifacts = temp.path().join("attempt");
    let args = args_of(dir, paths, &artifacts)?;
    let settings = args.clone().validate().unwrap();
    let worker = Replay::new(dir, paths, args.map_model.as_deref().unwrap(), &settings);
    let _ = amr::scan::run::run_scan(&settings, &worker, None).await;
    if let Some(keep) = std::env::var_os("AMR_REPLAY_KEEP") {
        let target = Path::new(&keep).join(dir.strip_prefix(&paths.now).unwrap_or(dir));
        std::fs::create_dir_all(target.parent().unwrap()).unwrap();
        std::fs::rename(&artifacts, &target).unwrap();
        return Some(Vec::new());
    }

    let mut differences: Vec<String> = worker
        .missing
        .lock()
        .unwrap()
        .iter()
        .map(|name| format!("{name}: asked for, but the attempt has no such record"))
        .collect();
    let mut names: Vec<String> = std::fs::read_dir(dir)
        .unwrap()
        .filter_map(|entry| entry.ok()?.file_name().into_string().ok())
        .filter(|name| !NOT_COMPARED.contains(&name.as_str()))
        .collect();
    names.sort();
    for name in &names {
        let saved = paths.to_now(&std::fs::read_to_string(dir.join(name)).unwrap());
        let Ok(new) = std::fs::read_to_string(artifacts.join(name)) else {
            differences.push(format!("{name}: not written"));
            continue;
        };
        if let Some(difference) = compare(name, &saved, &new, mask_keys) {
            differences.push(format!("{name}: {difference}"));
        }
    }
    for entry in std::fs::read_dir(&artifacts).unwrap().flatten() {
        let name = entry.file_name().into_string().unwrap();
        if !names.contains(&name) && !NOT_COMPARED.contains(&name.as_str()) {
            differences.push(format!("{name}: written but not saved"));
        }
    }
    Some(differences)
}

/// Compare one artifact. Exact bytes, except for the fields named here.
fn compare(name: &str, saved: &str, new: &str, mask_keys: bool) -> Option<String> {
    if saved == new {
        return None;
    }
    let at = saved
        .bytes()
        .zip(new.bytes())
        .position(|(a, b)| a != b)
        .unwrap_or(saved.len().min(new.len()));
    let around = |text: &str| {
        let start = text.floor_char_boundary(at.saturating_sub(40));
        let end = text.ceil_char_boundary((at + 40).min(text.len()));
        text[start..end].to_owned()
    };
    let bytes = format!(
        "first byte difference: saved {:?} new {:?}",
        around(saved),
        around(new)
    );
    let texts = (saved, new);
    let (Ok(mut saved), Ok(mut new)) = (
        serde_json::from_str::<Value>(saved),
        serde_json::from_str::<Value>(new),
    ) else {
        return Some("text differs".into());
    };
    let mut notes = Vec::new();
    match name {
        // The fork's binary at the time also wrote three keys for a removed
        // feature, always false or null.
        "config.json" => {
            for key in [
                "expand_coverage",
                "expand_coverage_files",
                "expand_coverage_budget",
            ] {
                if saved.as_object_mut().unwrap().remove(key).is_some() {
                    notes.push(format!("{key} not written"));
                }
            }
        }
        "report.json" => {
            for value in [&mut saved, &mut new] {
                value.as_object_mut().unwrap().remove("duration_ms");
            }
            notes.push("duration_ms is wall time".into());
            notes.push(close(texts, &mut saved, &mut new, &["cost_usd"]));
        }
        // The fork summed prior spend in directory listing order.
        "refine-summary.json" => {
            notes.push(close(
                texts,
                &mut saved,
                &mut new,
                &["cost_usd", "prior_usd", "spent_usd"],
            ));
        }
        "refine-spend.json" => {
            notes.push(close(texts, &mut saved, &mut new, &["prior_usd"]));
        }
        "refine-plan.json" if mask_keys => {
            for value in [&mut saved, &mut new] {
                value["planner_key"] = Value::Null;
                for worker in value["workers"].as_array_mut().unwrap() {
                    worker["key"] = Value::Null;
                }
            }
            notes.push("keys hash the root path; not compared".into());
        }
        _ => {}
    }
    if saved != new {
        return Some(format!("value differs: saved {saved} new {new}"));
    }
    let notes: Vec<_> = notes.into_iter().filter(|note| !note.is_empty()).collect();
    Some(if notes.is_empty() {
        format!("same value, other bytes; {bytes}")
    } else {
        format!("equal except: {}", notes.join("; "))
    })
}

/// Make top-level float fields that are sums equal when they differ by
/// rounding only. The number texts are compared, because the default parser
/// can read two different texts as one value.
fn close(texts: (&str, &str), saved: &mut Value, new: &mut Value, keys: &[&str]) -> String {
    let number = |text: &str, key: &str| -> Option<String> {
        let marker = format!("\n  \"{key}\": ");
        let start = text.find(&marker)? + marker.len();
        let rest = &text[start..];
        let end = rest.find([',', '\n']).unwrap_or(rest.len());
        Some(rest[..end].to_owned())
    };
    let mut notes = Vec::new();
    for key in keys {
        let (Some(a), Some(b)) = (saved[key].as_f64(), new[key].as_f64()) else {
            continue;
        };
        if (a - b).abs() <= 1e-12 * a.abs().max(1.0) {
            let (saved_text, new_text) = (number(texts.0, key), number(texts.1, key));
            if saved_text != new_text {
                notes.push(format!(
                    "{key} {} vs {} (summation order)",
                    saved_text.unwrap_or_default(),
                    new_text.unwrap_or_default()
                ));
            }
            new[*key] = saved[*key].clone();
        }
    }
    notes.join(", ")
}

/// Copy the fixtures to `dir`, outside any repository, with the saved
/// location in run records moved to the copy. Snapshot files are copied
/// unchanged.
fn copy_fixtures(dir: &Path) -> Paths {
    let now = dir.canonicalize().unwrap().join("heldout");
    let paths = Paths {
        saved: SAVED_PREFIX.into(),
        now: now.to_string_lossy().into_owned(),
    };
    copy_tree(&common::fixtures(), &now, &paths, false);
    paths
}

fn copy_tree(from: &Path, to: &Path, paths: &Paths, in_snapshot: bool) {
    std::fs::create_dir_all(to).unwrap();
    for entry in std::fs::read_dir(from).unwrap().flatten() {
        let target = to.join(entry.file_name());
        let snapshot = in_snapshot || entry.file_name() == "snapshots";
        if entry.file_type().unwrap().is_dir() {
            copy_tree(&entry.path(), &target, paths, snapshot);
        } else if snapshot {
            std::fs::copy(entry.path(), &target).unwrap();
        } else {
            let bytes = std::fs::read(entry.path()).unwrap();
            match String::from_utf8(bytes) {
                Ok(text) => std::fs::write(&target, paths.to_now(&text)).unwrap(),
                Err(error) => std::fs::write(&target, error.into_bytes()).unwrap(),
            }
        }
    }
}

#[tokio::test]
async fn saved_attempts_should_replay_to_the_same_artifacts() {
    let copy = tempfile::tempdir().unwrap();
    let paths = copy_fixtures(copy.path());
    let mut report = Vec::new();
    for relative in [
        "amr/runs/mapreduce/realvuln-dvna-1/attempt-0",
        "amr/runs/mapreduce/realvuln-dvna-1/attempt-1",
        "amr/runs/mapreduce/realvuln-dvna-1/attempt-2",
        "amr-fb/runs/mapreduce-fb/realvuln-dvna-1/attempt-0",
    ] {
        let dir = Path::new(&paths.now).join(relative);
        let differences = replay(&dir, &paths, true).await.expect("supported attempt");
        let unexplained: Vec<_> = differences
            .iter()
            .filter(|difference| !difference.contains("equal except"))
            .collect();
        assert!(unexplained.is_empty(), "{relative}:\n{unexplained:#?}");
        report.push(format!("{relative}: {differences:#?}"));
    }
    eprintln!("{}", report.join("\n"));
}

/// Every saved attempt under `AMR_HELDOUT_COPY`: a copy of the held-out
/// runs and snapshots whose run records name the copy instead of
/// [`SAVED_PREFIX`].
#[tokio::test]
#[ignore = "needs AMR_HELDOUT_COPY with a copy of the saved held-out runs"]
async fn every_saved_attempt_should_replay_to_the_same_artifacts() {
    let Some(root) = std::env::var_os("AMR_HELDOUT_COPY") else {
        panic!("set AMR_HELDOUT_COPY");
    };
    let root = PathBuf::from(root).canonicalize().unwrap();
    let paths = Paths {
        saved: SAVED_PREFIX.into(),
        now: root.to_string_lossy().into_owned(),
    };
    let mut dirs = Vec::new();
    collect(&root, 0, &mut dirs);
    dirs.sort();
    if let Some(only) = std::env::var_os("AMR_REPLAY_ONLY") {
        let only = only.to_string_lossy().into_owned();
        dirs.retain(|dir| dir.to_string_lossy().contains(&only));
    }
    let (mut replayed, mut skipped, mut failed) = (0, Vec::new(), Vec::new());
    let mut explained = BTreeMap::<String, usize>::new();
    for dir in &dirs {
        match replay(dir, &paths, true).await {
            None => skipped.push(dir.display().to_string()),
            Some(differences) => {
                replayed += 1;
                for difference in &differences {
                    if difference.contains("equal except") {
                        let kind = difference.split(':').next().unwrap_or_default().to_owned();
                        *explained.entry(kind).or_default() += 1;
                    } else {
                        failed.push(format!("{}: {difference}", dir.display()));
                    }
                }
            }
        }
    }
    eprintln!(
        "replayed {replayed}, skipped {} (unsupported mode or no plan); explained differences by file: {explained:?}",
        skipped.len()
    );
    assert!(replayed > 0);
    assert!(failed.is_empty(), "{}", failed.join("\n"));
}

fn collect(dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    if depth > 6 || dir.file_name().is_some_and(|name| name == "snapshots") {
        return;
    }
    if dir.join("config.json").is_file()
        && dir
            .file_name()
            .is_some_and(|name| name.to_string_lossy().starts_with("attempt-"))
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
