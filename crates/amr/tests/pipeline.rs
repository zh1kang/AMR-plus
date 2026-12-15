//! The whole pipeline through `ModelWorker` and the read-only tools, with a
//! scripted provider: a fresh scan, resumes after an interruption at each
//! stage, and a failed shard that a resume repairs.
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use amr::artifact::report::{ExecutionStatus, IncompleteCause, ScanReport};
use amr::error::ProviderError;
use amr::provider::{
    Block, ChatFailure, ChatProvider, ChatRequest, Completion, Message, StopReason, Usage,
};
use amr::scan::config::ScanArgs;
use amr::scan::run::run_scan;
use amr::tool::ReadScope;
use amr::worker::{ModelWorker, read_tools};
use serde_json::{Value, json};

const MODEL: &str = "deepseek-chat";

/// Answers each role from its prompt and records which assignment asked.
struct Scripted {
    asked: Mutex<Vec<String>>,
    failing: Vec<String>,
}

impl Scripted {
    fn new(failing: &[&str]) -> Arc<Self> {
        Arc::new(Self {
            asked: Mutex::new(Vec::new()),
            failing: failing.iter().map(|id| (*id).to_owned()).collect(),
        })
    }

    /// Assignments asked for, in sorted order, each once.
    fn assignments(&self) -> Vec<String> {
        let mut asked = self.asked.lock().unwrap().clone();
        asked.sort();
        asked.dedup();
        asked
    }
}

fn prompt_of(request: &ChatRequest) -> &str {
    let Some(Message::User(blocks)) = request.messages.first() else {
        return "";
    };
    blocks
        .iter()
        .find_map(|block| match block {
            Block::Text(text) => Some(text.as_str()),
            _ => None,
        })
        .unwrap_or_default()
}

fn fenced(value: &Value) -> String {
    format!("```json\n{value}\n```")
}

/// A finding for every numbered candidate `- N: /abs/path:LINE [...]`.
fn map_answer(prompt: &str) -> String {
    let mut findings = Vec::new();
    let mut dispositions = Vec::new();
    for line in prompt.lines() {
        let Some((number, rest)) = line
            .strip_prefix("- ")
            .and_then(|line| line.split_once(": "))
        else {
            continue;
        };
        let Ok(number) = number.parse::<u64>() else {
            continue;
        };
        let location = rest.split(" [").next().unwrap();
        let (file, line) = location.rsplit_once(':').unwrap();
        let line: u64 = line.parse().unwrap();
        findings.push(json!({
            "id": "x", "cwe": "CWE-95", "file": file, "line_range": [line, line],
            "severity": "P1", "confidence": 0.8, "title": "Code injection through eval",
            "root_cause": "request data reaches eval", "exploit_preconditions": "",
            "evidence": "eval(input)",
        }));
        dispositions.push(json!({"candidate": number, "status": "investigated"}));
    }
    fenced(&json!({"findings": findings, "dispositions": dispositions}))
}

fn reduce_answer(prompt: &str) -> String {
    let (_, findings) = prompt.split_once("Input findings: ").unwrap();
    let findings: Vec<Value> = serde_json::from_str(findings).unwrap();
    let ids: Vec<&str> = findings
        .iter()
        .map(|finding| finding["id"].as_str().unwrap())
        .collect();
    let priorities: BTreeMap<&str, &str> = ids.iter().map(|id| (*id, "P1")).collect();
    fenced(&json!({"accepted": ids, "rejections": {}, "priorities": priorities}))
}

#[async_trait::async_trait]
impl ChatProvider for Scripted {
    async fn complete(&self, request: &ChatRequest) -> Result<Completion, ChatFailure> {
        let prompt = prompt_of(request);
        let (assignment, text) = if request
            .tools
            .iter()
            .any(|tool| tool.name == "SourceInventory")
        {
            let plan = json!({"selectors": [{
                "id": "eval-call", "purpose": "dynamic code evaluation",
                "languages": ["javascript"],
                "matcher": {"kind": "lexical", "pattern": "eval\\("},
            }]});
            ("planner".to_owned(), fenced(&plan))
        } else if let Some((_, rest)) = prompt.split_once("\nSHARD: ") {
            let id = rest.lines().next().unwrap().to_owned();
            (id, map_answer(prompt))
        } else if prompt.contains("Input findings: ") {
            let findings = prompt.split_once("Input findings: ").unwrap().1;
            (format!("reduce {findings}"), reduce_answer(prompt))
        } else {
            panic!("unexpected prompt: {prompt}");
        };
        self.asked.lock().unwrap().push(assignment.clone());
        if self.failing.contains(&assignment) {
            return Err(ChatFailure::Request(ProviderError::Overloaded));
        }
        Ok(Completion {
            text,
            tool_calls: Vec::new(),
            stop_reason: StopReason::EndTurn,
            usage: Usage {
                input_tokens: 1_000,
                output_tokens: 100,
                ..Usage::default()
            },
        })
    }
}

/// A repository with one `eval(` call in each of three files.
fn repository(base: &Path) -> PathBuf {
    let root = base.join("repo");
    std::fs::create_dir_all(root.join("src")).unwrap();
    for name in ["a", "b", "c"] {
        std::fs::write(
            root.join(format!("src/{name}.js")),
            format!(
                "const input = process.argv[2];\nmodule.exports = () => eval(input); // {name}\n"
            ),
        )
        .unwrap();
    }
    root.canonicalize().unwrap()
}

fn args(root: &Path, artifacts: PathBuf) -> ScanArgs {
    ScanArgs {
        root: root.to_path_buf(),
        artifacts: Some(artifacts),
        completion: true,
        task: Some("Find code injection.".into()),
        plan: None,
        resume_from: None,
        model: MODEL.into(),
        planner_model: None,
        map_model: None,
        reduce_model: None,
        planner_turns: 4,
        map_turns: 4,
        reduce_turns: 2,
        map_wrap_up: false,
        batch_size: 1,
        max_concurrency: 2,
        output_tokens: 4_096,
        reducer: None,
        refine: None,
    }
}

fn resume_args(root: &Path, artifacts: PathBuf, plan: &Path, parent: &Path) -> ScanArgs {
    ScanArgs {
        task: None,
        plan: Some(plan.to_path_buf()),
        resume_from: Some(parent.to_path_buf()),
        ..args(root, artifacts)
    }
}

async fn scan(provider: &Arc<Scripted>, root: &Path, args: ScanArgs) -> ScanReport {
    let settings = args.validate().unwrap();
    let worker = ModelWorker::new(
        provider.clone(),
        read_tools(ReadScope::new(root).unwrap(), None),
        settings.output_tokens,
    );
    run_scan(&settings, &worker, None).await.unwrap()
}

fn read(path: &Path) -> Value {
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

/// Copy the files of `from` that `keep` admits to the new directory `to`.
fn copy_some(from: &Path, to: &Path, keep: impl Fn(&str) -> bool) {
    std::fs::create_dir(to).unwrap();
    for entry in std::fs::read_dir(from).unwrap().flatten() {
        let name = entry.file_name().into_string().unwrap();
        if keep(&name) {
            std::fs::copy(entry.path(), to.join(&name)).unwrap();
        }
    }
}

fn shards(asked: &[String]) -> Vec<&str> {
    asked
        .iter()
        .filter(|id| id.starts_with("shard-"))
        .map(String::as_str)
        .collect()
}

fn reduces(asked: &[String]) -> usize {
    asked.iter().filter(|id| id.starts_with("reduce ")).count()
}

/// Where a scan stopped: the stage, the records it had written besides the
/// plan files, the shards a resume runs again and the reducer calls it makes.
type Interruption = (
    &'static str,
    &'static [&'static str],
    &'static [&'static str],
    usize,
);

fn interruptions() -> [Interruption; 5] {
    [
        (
            "after the plan",
            &[],
            &["shard-0000", "shard-0001", "shard-0002"],
            3,
        ),
        (
            "during map",
            &["shard-0000.json"],
            &["shard-0001", "shard-0002"],
            3,
        ),
        (
            "after map",
            &[
                "shard-0000.json",
                "shard-0001.json",
                "shard-0002.json",
                "map-findings.json",
            ],
            &[],
            3,
        ),
        (
            "during reduce",
            &[
                "shard-0000.json",
                "shard-0001.json",
                "shard-0002.json",
                "map-findings.json",
                "reduce-0001.json",
            ],
            &[],
            2,
        ),
        (
            "after reduce",
            &[
                "shard-0000.json",
                "shard-0001.json",
                "shard-0002.json",
                "map-findings.json",
                "reduce-0000.json",
                "reduce-0001.json",
                "reduce-0002.json",
            ],
            &[],
            0,
        ),
    ]
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_scan_interrupted_at_any_stage_should_resume_to_the_same_report() {
    let temp = tempfile::tempdir().unwrap();
    let root = repository(temp.path());
    let runs = temp.path().join("runs");
    std::fs::create_dir(&runs).unwrap();

    let provider = Scripted::new(&[]);
    let first = runs.join("attempt-0");
    let report = scan(&provider, &root, args(&root, first.clone())).await;
    let execution = report.execution.as_ref().unwrap();
    assert_eq!(
        execution.status,
        ExecutionStatus::Complete,
        "{}",
        std::fs::read_to_string(first.join("shard-0000.json")).unwrap_or_default()
    );
    assert_eq!((report.shards, report.worker_failures), (3, 0));
    assert_eq!(report.findings.len(), 3);
    let asked = provider.assignments();
    assert_eq!(shards(&asked), ["shard-0000", "shard-0001", "shard-0002"]);
    assert_eq!(reduces(&asked), 3);
    assert!(asked.contains(&"planner".to_owned()));
    let expected = read(&first.join("report.json"))["findings"].clone();

    let base = ["config.json", "files.json", "plan.json", "shards.json"];
    for (index, (stage, kept, rerun, reduce_calls)) in interruptions().into_iter().enumerate() {
        let parent = runs.join(format!("interrupted-{index}"));
        copy_some(&first, &parent, |name| {
            base.contains(&name) || kept.contains(&name)
        });
        let provider = Scripted::new(&[]);
        let attempt = runs.join(format!("resumed-{index}"));
        let report = scan(
            &provider,
            &root,
            resume_args(&root, attempt.clone(), &first.join("plan.json"), &parent),
        )
        .await;
        let asked = provider.assignments();
        assert_eq!(shards(&asked), rerun, "map work {stage}");
        assert_eq!(reduces(&asked), reduce_calls, "reduce work {stage}");
        assert!(!asked.contains(&"planner".to_owned()), "{stage}");
        assert_eq!(
            report.execution.as_ref().unwrap().status,
            ExecutionStatus::Complete,
            "{stage}"
        );
        assert_eq!(
            read(&attempt.join("report.json"))["findings"],
            expected,
            "{stage}"
        );
        for name in kept.iter().filter(|name| name.starts_with("shard-")) {
            assert!(
                read(&attempt.join(name))["reused_from"].is_string(),
                "{stage}: {name}"
            );
        }
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_failed_shard_should_be_counted_and_repaired_by_a_resume() {
    let temp = tempfile::tempdir().unwrap();
    let root = repository(temp.path());
    let runs = temp.path().join("runs");
    std::fs::create_dir(&runs).unwrap();

    let failing = Scripted::new(&["shard-0001"]);
    let first = runs.join("attempt-0");
    let report = scan(&failing, &root, args(&root, first.clone())).await;
    let execution = report.execution.as_ref().unwrap();
    assert_eq!(report.worker_failures, 1);
    assert_eq!(execution.status, ExecutionStatus::Incomplete);
    assert!(
        execution
            .incomplete_causes
            .contains(&IncompleteCause::UnresolvedShards)
    );
    assert_eq!(execution.coverage.dispatched_shards, 3);
    assert_eq!(execution.coverage.unresolved_shards, 1);
    assert_eq!(report.findings.len(), 2);
    let record = read(&first.join("shard-0001.json"));
    assert_eq!(record["status"], "incomplete");
    assert_eq!(record["outcome"], "provider_error");
    assert_eq!(read(&first.join("report.json"))["worker_failures"], 1);

    let healthy = Scripted::new(&[]);
    let second = runs.join("attempt-1");
    let report = scan(
        &healthy,
        &root,
        resume_args(&root, second.clone(), &first.join("plan.json"), &first),
    )
    .await;
    let asked = healthy.assignments();
    assert_eq!(shards(&asked), ["shard-0001"]);
    assert_eq!(
        reduces(&asked),
        3,
        "the Map findings changed, so Reduce runs again"
    );
    assert_eq!(report.worker_failures, 0);
    assert_eq!(
        report.execution.as_ref().unwrap().status,
        ExecutionStatus::Complete
    );
    assert_eq!(report.findings.len(), 3);
}
