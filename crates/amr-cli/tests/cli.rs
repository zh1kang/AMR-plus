//! The `amr` binary against a local Chat Completions server that answers
//! each worker role from its prompt.
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::Output;
use std::sync::{Arc, Mutex};

use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};

const MODEL: &str = "deepseek-chat";

/// Answers requests; a map shard named in `failing` gets HTTP 400.
struct Server {
    base_url: String,
    requests: Arc<Mutex<usize>>,
}

impl Server {
    async fn start(failing: Option<&'static str>) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base_url = format!("http://{}/v1", listener.local_addr().unwrap());
        let requests = Arc::new(Mutex::new(0));
        let counter = requests.clone();
        tokio::spawn(async move {
            loop {
                let (socket, _) = listener.accept().await.unwrap();
                let counter = counter.clone();
                tokio::spawn(async move { serve(socket, failing, &counter).await });
            }
        });
        Self { base_url, requests }
    }
}

async fn serve(mut socket: TcpStream, failing: Option<&str>, requests: &Mutex<usize>) {
    let mut data = Vec::new();
    let mut buf = [0u8; 8192];
    let head_end = loop {
        let n = socket.read(&mut buf).await.unwrap();
        if n == 0 {
            return;
        }
        data.extend_from_slice(&buf[..n]);
        if let Some(at) = data.windows(4).position(|w| w == b"\r\n\r\n") {
            break at + 4;
        }
    };
    let head = String::from_utf8_lossy(&data[..head_end]).to_lowercase();
    let length: usize = head
        .lines()
        .find_map(|line| line.strip_prefix("content-length:"))
        .map_or(0, |value| value.trim().parse().unwrap());
    while data.len() < head_end + length {
        let n = socket.read(&mut buf).await.unwrap();
        data.extend_from_slice(&buf[..n]);
    }
    *requests.lock().unwrap() += 1;
    let body: Value = serde_json::from_slice(&data[head_end..]).unwrap();
    let response = if let Some(text) = answer(&body, failing) {
        let event = |value: Value| format!("data: {value}\n\n");
        format!(
            "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n{}{}{}data: [DONE]\n\n",
            event(json!({"choices": [{"index": 0, "delta": {"content": text}}]})),
            event(json!({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})),
            event(
                json!({"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})
            ),
        )
    } else {
        let body = r#"{"error":"bad request"}"#;
        format!(
            "HTTP/1.1 400 Bad Request\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            body.len()
        )
    };
    let _ = socket.write_all(response.as_bytes()).await;
    let _ = socket.shutdown().await;
}

fn fenced(value: &Value) -> String {
    format!("```json\n{value}\n```")
}

/// The answer of the role that `body` asks, or `None` for a failing shard.
fn answer(body: &Value, failing: Option<&str>) -> Option<String> {
    let prompt = body["messages"]
        .as_array()
        .unwrap()
        .iter()
        .find(|message| message["role"] == "user")
        .map(|message| match &message["content"] {
            Value::String(text) => text.clone(),
            parts => parts
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|part| part["text"].as_str())
                .collect(),
        })
        .unwrap_or_default();
    let planner = body["tools"]
        .as_array()
        .into_iter()
        .flatten()
        .any(|tool| tool["function"]["name"] == "SourceInventory");
    if planner {
        return Some(fenced(&json!({"selectors": [{
            "id": "eval-call", "purpose": "dynamic code evaluation",
            "languages": ["javascript"],
            "matcher": {"kind": "lexical", "pattern": "eval\\("},
        }]})));
    }
    if let Some((_, rest)) = prompt.split_once("\nSHARD: ") {
        if failing.is_some_and(|id| rest.starts_with(id)) {
            return None;
        }
        let mut findings = Vec::new();
        let mut dispositions = Vec::new();
        for line in prompt.lines() {
            let Some((number, rest)) = line.strip_prefix("- ").and_then(|l| l.split_once(": "))
            else {
                continue;
            };
            let Ok(number) = number.parse::<u64>() else {
                continue;
            };
            let (file, line) = rest.split(" [").next().unwrap().rsplit_once(':').unwrap();
            let line: u64 = line.parse().unwrap();
            findings.push(json!({
                "id": "x", "cwe": "CWE-95", "file": file, "line_range": [line, line],
                "severity": "P1", "confidence": 0.8, "title": "Code injection through eval",
                "root_cause": "argument reaches eval", "exploit_preconditions": "",
                "evidence": "eval(input)",
            }));
            dispositions.push(json!({"candidate": number, "status": "investigated"}));
        }
        return Some(fenced(
            &json!({"findings": findings, "dispositions": dispositions}),
        ));
    }
    let (_, findings) = prompt.split_once("Input findings: ").unwrap();
    let findings: Vec<Value> = serde_json::from_str(findings).unwrap();
    let ids: Vec<&str> = findings.iter().map(|f| f["id"].as_str().unwrap()).collect();
    let priorities: BTreeMap<&str, &str> = ids.iter().map(|id| (*id, "P1")).collect();
    Some(fenced(
        &json!({"accepted": ids, "rejections": {}, "priorities": priorities}),
    ))
}

fn repository(base: &Path) -> PathBuf {
    let root = base.join("repo");
    std::fs::create_dir_all(root.join("src")).unwrap();
    for name in ["a", "b"] {
        std::fs::write(
            root.join(format!("src/{name}.js")),
            "const input = process.argv[2];\nmodule.exports = () => eval(input);\n",
        )
        .unwrap();
    }
    root
}

/// Run `amr` with a clean environment: only `PATH` and a dummy key.
async fn amr(base_url: &str, args: Vec<String>) -> Output {
    let base_url = base_url.to_owned();
    tokio::task::spawn_blocking(move || {
        std::process::Command::new(env!("CARGO_BIN_EXE_amr"))
            .env_clear()
            .env("PATH", std::env::var_os("PATH").unwrap_or_default())
            .env("AMR_API_KEY", "test-key")
            .args([
                "--api-base-url",
                &base_url,
                "--model",
                MODEL,
                "security-scan",
            ])
            .args(args)
            .output()
            .unwrap()
    })
    .await
    .unwrap()
}

fn scan_args(root: &Path, artifacts: &Path, extra: &[&str]) -> Vec<String> {
    let mut args: Vec<String> = [
        root.to_str().unwrap(),
        "--completion",
        "--task",
        "Find code injection.",
        "--batch-size",
        "1",
        "--artifacts",
        artifacts.to_str().unwrap(),
    ]
    .iter()
    .map(|arg| (*arg).to_owned())
    .collect();
    args.extend(extra.iter().map(|arg| (*arg).to_owned()));
    args
}

fn read(path: &Path) -> Value {
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_complete_scan_should_write_the_artifacts_and_exit_on_the_threshold() {
    let temp = tempfile::tempdir().unwrap();
    let root = repository(temp.path());
    let server = Server::start(None).await;

    let artifacts = temp.path().join("attempt-0");
    let output = amr(
        &server.base_url,
        scan_args(&root, &artifacts, &["--format", "json"]),
    )
    .await;
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert_eq!(output.status.code(), Some(2), "{stderr}");
    assert!(stderr.contains("2 finding(s), 2 at/above P1"), "{stderr}");
    let report = std::fs::read(artifacts.join("report.json")).unwrap();
    assert_eq!(output.stdout, [report.as_slice(), b"\n"].concat());
    let report: Value = serde_json::from_slice(&report).unwrap();
    assert_eq!(report["execution"]["status"], "complete");

    let harness = std::fs::read_to_string(artifacts.join("harness.json")).unwrap();
    assert!(harness.ends_with("}\n"));
    let harness: Value = serde_json::from_str(&harness).unwrap();
    assert_eq!(harness["agent_code_version"], "0.30.0");
    assert_eq!(harness["map_model"], MODEL);
    assert_eq!(
        harness["worker"]["tools"],
        json!(["FileRead", "Grep", "Glob"])
    );
    assert!(harness["build"]["commit"].is_string());

    let budget = read(&artifacts.join("budget.json"));
    let requests = *server.requests.lock().unwrap() as u64;
    assert_eq!(budget["usage"]["requests"], requests);
    assert_eq!(budget["usage"]["tokens_reported"], requests * 1_100);
    assert_eq!(budget["limits"]["output_per_request"], 4096);
    let mut recorded = 0;
    for entry in std::fs::read_dir(&artifacts).unwrap().flatten() {
        let name = entry.file_name().into_string().unwrap();
        if ["plan-attempt-", "shard-", "reduce-"]
            .iter()
            .any(|prefix| name.starts_with(prefix))
        {
            let usage = &read(&entry.path())["usage"];
            recorded += ["input", "cached_input", "output", "cache_creation"]
                .iter()
                .map(|key| usage[key].as_u64().unwrap())
                .sum::<u64>();
        }
    }
    assert_eq!(budget["usage"]["tokens_reported"], recorded);
    assert!(
        !String::from_utf8_lossy(&std::fs::read(artifacts.join("config.json")).unwrap())
            .contains("test-key")
    );

    let quiet = temp.path().join("attempt-1");
    let output = amr(
        &server.base_url,
        scan_args(&root, &quiet, &["--severity-threshold", "P0"]),
    )
    .await;
    assert_eq!(output.status.code(), Some(0));
    assert!(String::from_utf8_lossy(&output.stdout).starts_with("# Security scan: 2 findings"));
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_failed_shard_should_exit_incomplete() {
    let temp = tempfile::tempdir().unwrap();
    let root = repository(temp.path());
    let server = Server::start(Some("shard-0001")).await;
    let artifacts = temp.path().join("attempt-0");
    let output = amr(
        &server.base_url,
        scan_args(
            &root,
            &artifacts,
            &["--severity-threshold", "P0", "--format", "json"],
        ),
    )
    .await;
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert_eq!(output.status.code(), Some(3), "{stderr}");
    assert!(stderr.contains("Warning: 1 worker(s) failed"), "{stderr}");
    let report = read(&artifacts.join("report.json"));
    assert_eq!(report["execution"]["status"], "incomplete");
    assert_eq!(report["worker_failures"], 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_rejected_artifact_directory_should_not_be_written() {
    let temp = tempfile::tempdir().unwrap();
    let root = repository(temp.path());
    let server = Server::start(None).await;
    let first = temp.path().join("attempt-0");
    let output = amr(
        &server.base_url,
        scan_args(&root, &first, &["--format", "json"]),
    )
    .await;
    assert_eq!(output.status.code(), Some(2));
    let saved = std::fs::read(first.join("harness.json")).unwrap();

    // The same directory again, then a directory inside the scan root.
    let output = amr(
        &server.base_url,
        scan_args(&root, &first, &["--format", "json"]),
    )
    .await;
    assert_eq!(output.status.code(), Some(1));
    assert_eq!(std::fs::read(first.join("harness.json")).unwrap(), saved);
    std::fs::create_dir(root.join("out")).unwrap();
    let inside = root.join("out");
    let output = amr(
        &server.base_url,
        scan_args(&root, &inside, &["--format", "json"]),
    )
    .await;
    assert_eq!(output.status.code(), Some(1));
    assert!(!inside.join("harness.json").exists());
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_scan_without_completion_should_fail_before_any_request() {
    let temp = tempfile::tempdir().unwrap();
    let root = repository(temp.path());
    let server = Server::start(None).await;
    let mut args = scan_args(&root, &temp.path().join("attempt-0"), &["--format", "json"]);
    args.retain(|arg| arg != "--completion");
    let output = amr(&server.base_url, args).await;
    assert_eq!(output.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&output.stderr).contains("only completion scans"));
    assert_eq!(*server.requests.lock().unwrap(), 0);
    assert!(!temp.path().join("attempt-0").exists());
}
