//! The Chat Completions client and the governed provider against a scripted
//! local HTTP server.
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::collections::VecDeque;
use std::fmt::Write as _;
use std::net::SocketAddr;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use amr::error::ProviderError;
use amr::provider::governed::{
    EventStream, Governed, REQUEST_DID_NOT_START, REQUEST_STREAM_TIMED_OUT, RetryPolicy,
    RunSettings, StreamEvent, Upstream,
};
use amr::provider::ledger::{BudgetUsage, reservation_tokens};
use amr::provider::openai::{INTERRUPTED_BEFORE_FINISH, OpenAiChat, request_body};
use amr::provider::pricing::cost_usd;
use amr::provider::{
    Block, ChatFailure, ChatProvider, ChatRequest, Completion, Message, StopReason, ToolCall,
    ToolChoice, ToolSchema, Usage,
};
use futures::StreamExt;
use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};

const MODEL: &str = "deepseek-v4.1-flash";
const RUN_OUTPUT_LIMIT: u64 = 65_536;

/// One scripted reply.
#[derive(Clone)]
enum Reply {
    /// A status with a body and extra headers.
    Status(u16, &'static str, Vec<(&'static str, &'static str)>),
    /// A 200 event stream; the connection closes after the last chunk.
    Sse(Vec<String>),
    /// No response at all.
    Silent,
    /// Response headers and the given chunks, then silence.
    StallAfter(Vec<String>),
    /// A slow 200 stream, for the concurrency check.
    Slow(Duration, Vec<String>),
}

/// A request as the server saw it.
struct Seen {
    head: String,
    body: Vec<u8>,
}

struct Server {
    addr: SocketAddr,
    seen: Arc<Mutex<Vec<Seen>>>,
    peak: Arc<AtomicUsize>,
}

impl Server {
    async fn start(script: Vec<Reply>) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let script = Arc::new(Mutex::new(VecDeque::from(script)));
        let seen = Arc::new(Mutex::new(Vec::new()));
        let active = Arc::new(AtomicUsize::new(0));
        let peak = Arc::new(AtomicUsize::new(0));
        let (seen2, peak2) = (seen.clone(), peak.clone());
        tokio::spawn(async move {
            loop {
                let (socket, _) = listener.accept().await.unwrap();
                let (script, seen, active, peak) =
                    (script.clone(), seen2.clone(), active.clone(), peak2.clone());
                tokio::spawn(async move {
                    let now = active.fetch_add(1, Ordering::SeqCst) + 1;
                    peak.fetch_max(now, Ordering::SeqCst);
                    serve(socket, &script, &seen, &active).await;
                });
            }
        });
        Self { addr, seen, peak }
    }

    fn base_url(&self) -> String {
        format!("http://{}/v1", self.addr)
    }

    fn requests(&self) -> usize {
        self.seen.lock().unwrap().len()
    }

    fn body(&self, index: usize) -> Vec<u8> {
        self.seen.lock().unwrap()[index].body.clone()
    }

    fn head(&self, index: usize) -> String {
        self.seen.lock().unwrap()[index].head.clone()
    }
}

/// Answer one request. The connection stops counting as active before it
/// closes, so a client that waits for the close cannot overlap it.
async fn serve(
    mut socket: TcpStream,
    script: &Mutex<VecDeque<Reply>>,
    seen: &Mutex<Vec<Seen>>,
    active: &AtomicUsize,
) {
    let mut data = Vec::new();
    let mut buf = [0u8; 8192];
    let head_end = loop {
        let n = socket.read(&mut buf).await.unwrap();
        if n == 0 {
            active.fetch_sub(1, Ordering::SeqCst);
            return;
        }
        data.extend_from_slice(&buf[..n]);
        if let Some(pos) = data.windows(4).position(|w| w == b"\r\n\r\n") {
            break pos + 4;
        }
    };
    let head = String::from_utf8_lossy(&data[..head_end]).to_string();
    let length: usize = head
        .lines()
        .find_map(|line| {
            let (name, value) = line.split_once(':')?;
            name.eq_ignore_ascii_case("content-length")
                .then(|| value.trim().parse().unwrap())
        })
        .unwrap_or(0);
    while data.len() < head_end + length {
        let n = socket.read(&mut buf).await.unwrap();
        data.extend_from_slice(&buf[..n]);
    }
    seen.lock().unwrap().push(Seen {
        head,
        body: data[head_end..head_end + length].to_vec(),
    });
    let reply = script
        .lock()
        .unwrap()
        .pop_front()
        .expect("a request beyond the script");
    match reply {
        Reply::Status(code, body, headers) => {
            let mut response = format!(
                "HTTP/1.1 {code} Scripted\r\nContent-Length: {}\r\nConnection: close\r\n",
                body.len()
            );
            for (name, value) in headers {
                writeln!(response, "{name}: {value}\r").unwrap();
            }
            response.push_str("\r\n");
            response.push_str(body);
            let _ = socket.write_all(response.as_bytes()).await;
        }
        Reply::Sse(chunks) => {
            let _ = socket.write_all(SSE_HEAD).await;
            for chunk in chunks {
                let _ = socket.write_all(chunk.as_bytes()).await;
                let _ = socket.flush().await;
            }
        }
        Reply::Silent => tokio::time::sleep(Duration::from_mins(1)).await,
        Reply::StallAfter(chunks) => {
            let _ = socket.write_all(SSE_HEAD).await;
            for chunk in chunks {
                let _ = socket.write_all(chunk.as_bytes()).await;
            }
            let _ = socket.flush().await;
            tokio::time::sleep(Duration::from_mins(1)).await;
        }
        Reply::Slow(delay, chunks) => {
            tokio::time::sleep(delay).await;
            let _ = socket.write_all(SSE_HEAD).await;
            for chunk in chunks {
                let _ = socket.write_all(chunk.as_bytes()).await;
            }
        }
    }
    active.fetch_sub(1, Ordering::SeqCst);
    let _ = socket.shutdown().await;
}

fn data(value: &Value) -> String {
    format!("data: {value}\n\n")
}

fn text_chunk(text: &str) -> String {
    data(&json!({"choices": [{"index": 0, "delta": {"content": text}}]}))
}

fn finish_chunk(reason: &str) -> String {
    data(&json!({"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}))
}

fn usage_chunk(prompt: u64, cached: u64, completion: u64) -> String {
    data(&json!({
        "choices": [],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "prompt_tokens_details": {"cached_tokens": cached},
        }
    }))
}

const DONE: &str = "data: [DONE]\n\n";
const SSE_HEAD: &[u8] =
    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n";

/// A complete answer with usage 100 prompt (40 cached) and 7 output.
fn answer(text: &str) -> Reply {
    Reply::Sse(vec![
        text_chunk(text),
        finish_chunk("stop"),
        usage_chunk(100, 40, 7),
        DONE.into(),
    ])
}

const ANSWER_USAGE: Usage = Usage {
    input_tokens: 60,
    output_tokens: 7,
    cache_read_tokens: 40,
    cache_write_tokens: 0,
};

fn simple_request() -> ChatRequest {
    ChatRequest {
        model: MODEL.into(),
        system: "You are a scanner.".into(),
        messages: vec![Message::User(vec![Block::Text("Scan.".into())])],
        tools: Vec::new(),
        tool_choice: ToolChoice::Auto,
        max_tokens: 4096,
        reasoning_effort: None,
    }
}

/// System, user text, assistant tool calls, tool results with trailing
/// user text, tools and `tool_choice` none.
fn conversation() -> ChatRequest {
    ChatRequest {
        model: MODEL.into(),
        system: "S".into(),
        messages: vec![
            Message::User(vec![Block::Text("task".into())]),
            Message::Assistant {
                content: vec![
                    Block::ToolUse {
                        id: "call_1".into(),
                        name: "Read".into(),
                        input: json!({"path": "a.js", "limit": 5}),
                    },
                    Block::ToolUse {
                        id: "call_2".into(),
                        name: "Grep".into(),
                        input: json!({"pattern": "x\"y"}),
                    },
                ],
                usage: Usage {
                    input_tokens: 10,
                    output_tokens: 3,
                    ..Usage::default()
                },
            },
            Message::User(vec![
                Block::ToolResult {
                    tool_use_id: "call_1".into(),
                    content: "one".into(),
                    is_error: false,
                },
                Block::ToolResult {
                    tool_use_id: "call_2".into(),
                    content: "two".into(),
                    is_error: true,
                },
                Block::Text("continue".into()),
            ]),
        ],
        tools: vec![ToolSchema {
            name: "Read".into(),
            description: "Read a file".into(),
            input_schema: json!({
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            }),
        }],
        tool_choice: ToolChoice::None,
        max_tokens: 1000,
        reasoning_effort: Some("high".into()),
    }
}

const CONVERSATION_BODY: &str = concat!(
    r#"{"max_tokens":1000,"messages":["#,
    r#"{"content":"S","role":"system"},"#,
    r#"{"content":"task","role":"user"},"#,
    r#"{"content":"","role":"assistant","tool_calls":["#,
    r#"{"function":{"arguments":"{\"limit\":5,\"path\":\"a.js\"}","name":"Read"},"id":"call_1","type":"function"},"#,
    r#"{"function":{"arguments":"{\"pattern\":\"x\\\"y\"}","name":"Grep"},"id":"call_2","type":"function"}]},"#,
    r#"{"content":"one","role":"tool","tool_call_id":"call_1"},"#,
    r#"{"content":"two","role":"tool","tool_call_id":"call_2"},"#,
    r#"{"content":[{"text":"continue","type":"text"}],"role":"user"}],"#,
    r#""model":"deepseek-v4.1-flash","reasoning_effort":"high","stream":true,"#,
    r#""stream_options":{"include_usage":true},"tool_choice":"none","#,
    r#""tools":[{"function":{"description":"Read a file","name":"Read","#,
    r#""parameters":{"properties":{"path":{"type":"string"}},"required":["path"],"type":"object"}},"#,
    r#""type":"function"}]}"#,
);

fn fast_policy() -> RetryPolicy {
    RetryPolicy {
        max_retries: 8,
        base_delay_ms: 1,
        max_delay_ms: 4,
        jitter: false,
        start_timeout: Duration::from_secs(10),
        stream_backstop: Duration::from_secs(10),
    }
}

fn governed(server: &Server, policy: RetryPolicy) -> Governed<OpenAiChat> {
    governed_with(server, policy, 4, false, MODEL)
}

fn governed_with(
    server: &Server,
    policy: RetryPolicy,
    max_in_flight: usize,
    standard_openai: bool,
    model: &str,
) -> Governed<OpenAiChat> {
    let client = OpenAiChat::new(&server.base_url(), "test-key".into()).unwrap();
    Governed::new(
        client,
        RunSettings {
            output_per_request: RUN_OUTPUT_LIMIT,
            max_in_flight,
            allowed_models: vec![model.into()],
            standard_openai,
        },
    )
    .with_policy(policy)
}

/// The reservation of `request` once the run limit replaced its own.
fn reserved(request: &ChatRequest) -> u64 {
    let mut request = request.clone();
    request.max_tokens = RUN_OUTPUT_LIMIT;
    reservation_tokens(&request)
}

/// Every attempt ended: nothing stays reserved, and each attempt either
/// reported usage or counts as unverified.
fn assert_settled(usage: &BudgetUsage, reservation: u64) {
    assert_eq!(usage.tokens_reserved, 0);
    assert!(usage.cost_reserved_usd.abs() < f64::EPSILON);
    assert_eq!(
        usage.tokens_unverified,
        usage.requests_without_usage * reservation
    );
    assert_eq!(usage.denied_requests, 0);
}

fn request_error(result: Result<Completion, ChatFailure>) -> ProviderError {
    match result {
        Err(ChatFailure::Request(error)) => error,
        other => panic!("expected a request failure, got {other:?}"),
    }
}

async fn open_error(server: &Server) -> ProviderError {
    let client = OpenAiChat::new(&server.base_url(), "test-key".into()).unwrap();
    match client.open(&simple_request()).await {
        Ok(_) => panic!("expected an error status"),
        Err(error) => error,
    }
}

async fn collect(mut events: EventStream) -> Vec<StreamEvent> {
    let mut all = Vec::new();
    while let Some(event) = events.next().await {
        all.push(event);
    }
    all
}

#[test]
fn request_body_is_byte_identical_to_the_legacy_body() {
    let body = serde_json::to_string(&request_body(&conversation())).unwrap();
    assert_eq!(body, CONVERSATION_BODY);
}

#[test]
fn a_request_without_tools_has_no_tool_fields_and_no_effort() {
    let body = serde_json::to_string(&request_body(&simple_request())).unwrap();
    assert_eq!(
        body,
        concat!(
            r#"{"max_tokens":4096,"messages":[{"content":"You are a scanner.","role":"system"},"#,
            r#"{"content":"Scan.","role":"user"}],"model":"deepseek-v4.1-flash","stream":true,"#,
            r#""stream_options":{"include_usage":true}}"#
        )
    );
}

#[test]
fn newer_openai_models_get_the_completion_token_field() {
    let mut request = simple_request();
    request.model = "gpt-5.4-mini".into();
    let body = request_body(&request);
    assert_eq!(body["max_completion_tokens"], json!(4096));
    assert!(body.get("max_tokens").is_none());
}

#[tokio::test]
async fn the_wire_carries_the_body_bytes_and_a_bearer_key() {
    let server = Server::start(vec![answer("ok")]).await;
    let provider = governed(&server, fast_policy());
    let mut request = conversation();
    request.max_tokens = RUN_OUTPUT_LIMIT;
    provider.complete(&conversation()).await.unwrap();
    assert_eq!(
        server.body(0),
        serde_json::to_vec(&request_body(&request)).unwrap()
    );
    let head = server.head(0).to_ascii_lowercase();
    assert!(head.starts_with("post /v1/chat/completions http/1.1\r\n"));
    assert!(head.contains("authorization: bearer test-key\r\n"));
    assert!(head.contains("content-type: application/json\r\n"));
}

#[tokio::test]
async fn statuses_map_to_provider_errors() {
    let cases: Vec<(Reply, ProviderError)> = vec![
        (
            Reply::Status(401, "bad key", vec![]),
            ProviderError::Auth("bad key".into()),
        ),
        (
            Reply::Status(403, "forbidden", vec![]),
            ProviderError::Auth("forbidden".into()),
        ),
        (
            Reply::Status(429, "", vec![("Retry-After", "2")]),
            ProviderError::RateLimited {
                retry_after_ms: 2000,
            },
        ),
        (
            Reply::Status(429, "", vec![]),
            ProviderError::RateLimited {
                retry_after_ms: 1000,
            },
        ),
        (
            Reply::Status(529, "busy", vec![]),
            ProviderError::Overloaded,
        ),
        (
            Reply::Status(413, "too big", vec![]),
            ProviderError::RequestTooLarge("too big".into()),
        ),
        (
            Reply::Status(400, "bad field", vec![]),
            ProviderError::Rejected {
                status: 400,
                body: "bad field".into(),
            },
        ),
        (
            Reply::Status(404, "no route", vec![]),
            ProviderError::Rejected {
                status: 404,
                body: "no route".into(),
            },
        ),
        (
            Reply::Status(500, "boom", vec![]),
            ProviderError::Network("500 Internal Server Error: boom".into()),
        ),
        (
            Reply::Status(503, "later", vec![]),
            ProviderError::Network("503 Service Unavailable: later".into()),
        ),
    ];
    for (reply, expected) in cases {
        let server = Server::start(vec![reply]).await;
        assert_eq!(open_error(&server).await.to_string(), expected.to_string());
    }
}

#[tokio::test]
async fn interleaved_tool_call_deltas_are_assembled_by_index() {
    let call = |index: u64, id: Option<&str>, name: Option<&str>, args: &str| {
        let mut function = json!({"arguments": args});
        if let Some(name) = name {
            function["name"] = json!(name);
        }
        let mut delta = json!({"index": index, "type": "function", "function": function});
        if let Some(id) = id {
            delta["id"] = json!(id);
        }
        data(&json!({"choices": [{"index": 0, "delta": {"tool_calls": [delta]}}]}))
    };
    let server = Server::start(vec![Reply::Sse(vec![
        data(&json!({"choices": [{"index": 0, "delta": {"reasoning_content": "plan"}}]})),
        call(0, Some("call_a"), Some("Read"), ""),
        call(1, Some("call_b"), Some("Grep"), "{\"pat"),
        call(0, None, None, "{\"path\":"),
        call(1, None, None, "tern\":\"x\"}"),
        call(0, None, None, "\"a.js\"}"),
        finish_chunk("tool_calls"),
        usage_chunk(50, 0, 20),
        DONE.into(),
    ])])
    .await;
    let completion = governed(&server, fast_policy())
        .complete(&simple_request())
        .await
        .unwrap();
    assert_eq!(completion.text, "");
    assert_eq!(completion.stop_reason, StopReason::ToolUse);
    assert_eq!(
        completion.tool_calls,
        vec![
            ToolCall {
                id: "call_a".into(),
                name: "Read".into(),
                input: json!({"path": "a.js"}),
            },
            ToolCall {
                id: "call_b".into(),
                name: "Grep".into(),
                input: json!({"pattern": "x"}),
            },
        ]
    );
}

#[tokio::test]
async fn a_second_tool_call_marks_output_like_a_streaming_caller_saw_it() {
    let server = Server::start(vec![Reply::Sse(vec![
        data(
            &json!({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "Read", "arguments": "{}"}}]}}]}),
        ),
        data(
            &json!({"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "b", "function": {"name": "Grep", "arguments": "{}"}}]}}]}),
        ),
        finish_chunk("tool_calls"),
        DONE.into(),
    ])])
    .await;
    let client = OpenAiChat::new(&server.base_url(), "test-key".into()).unwrap();
    let events = collect(client.open(&simple_request()).await.ok().unwrap()).await;
    assert_eq!(events[0], StreamEvent::ToolCall);
    assert!(matches!(&events[1], StreamEvent::Done(done) if done.tool_calls.len() == 2));
}

#[tokio::test]
async fn a_success_settles_its_reservation_with_the_reported_usage() {
    let server = Server::start(vec![answer("hello")]).await;
    let provider = governed(&server, fast_policy());
    let completion = provider.complete(&simple_request()).await.unwrap();
    assert_eq!(completion.text, "hello");
    assert_eq!(completion.stop_reason, StopReason::EndTurn);
    assert_eq!(completion.usage, ANSWER_USAGE);
    let usage = provider.usage();
    let reservation = reserved(&simple_request());
    assert_eq!(usage.requests, 1);
    assert_eq!(usage.tokens_reported, 107);
    assert_eq!(usage.tokens_released, reservation - 107);
    assert_eq!(usage.reservation_overrun_tokens, 0);
    assert_eq!(usage.unpriced_requests, 1);
    assert_eq!(usage.cost_reported_estimate_usd, None);
    assert_eq!(usage.estimated_cost_usd(), None);
    assert_settled(&usage, reservation);
}

#[tokio::test]
async fn the_run_output_limit_replaces_the_request_limit() {
    let server = Server::start(vec![answer("a")]).await;
    governed(&server, fast_policy())
        .complete(&simple_request())
        .await
        .unwrap();
    let body: Value = serde_json::from_slice(&server.body(0)).unwrap();
    assert_eq!(body["max_tokens"], json!(RUN_OUTPUT_LIMIT));
}

#[tokio::test]
async fn rate_limits_are_retried_after_at_least_retry_after() {
    let limited = || Reply::Status(429, "slow down", vec![("Retry-After", "0.05")]);
    let server = Server::start(vec![limited(), limited(), answer("ok")]).await;
    let provider = governed(&server, fast_policy());
    provider.complete(&simple_request()).await.unwrap();
    let usage = provider.usage();
    assert_eq!(server.requests(), 3);
    assert_eq!(usage.requests, 3);
    assert_eq!(usage.transient_retries, 2);
    assert_eq!(usage.requests_without_usage, 2);
    assert_eq!(usage.tokens_reported, 107);
    assert!(usage.backoff_ms >= 100, "backoff {}", usage.backoff_ms);
    assert_settled(&usage, reserved(&simple_request()));
}

#[tokio::test]
async fn server_errors_use_all_eight_retries_then_fail() {
    let script = vec![Reply::Status(500, "boom", vec![]); 9];
    let server = Server::start(script).await;
    let provider = governed(&server, fast_policy());
    let error = request_error(provider.complete(&simple_request()).await);
    assert_eq!(
        error.to_string(),
        "request retry policy exhausted: network error: 500 Internal Server Error: boom"
    );
    let usage = provider.usage();
    assert_eq!(server.requests(), 9);
    assert_eq!(usage.requests, 9);
    assert_eq!(usage.transient_retries, 8);
    assert_eq!(usage.requests_without_usage, 9);
    assert_settled(&usage, reserved(&simple_request()));
}

#[tokio::test]
async fn overload_is_retried() {
    let server = Server::start(vec![Reply::Status(529, "", vec![]), answer("ok")]).await;
    let provider = governed(&server, fast_policy());
    provider.complete(&simple_request()).await.unwrap();
    assert_eq!(provider.usage().transient_retries, 1);
}

#[tokio::test]
async fn client_errors_and_auth_failures_are_not_retried() {
    for (reply, expected) in [
        (
            Reply::Status(400, "bad", vec![]),
            "request rejected with status 400: bad",
        ),
        (
            Reply::Status(401, "key", vec![]),
            "authentication failed: key",
        ),
        (Reply::Status(413, "big", vec![]), "request too large: big"),
        (
            Reply::Status(401, "echo: Bearer test-key", vec![]),
            "authentication failed: echo: Bearer [redacted]",
        ),
    ] {
        let server = Server::start(vec![reply]).await;
        let provider = governed(&server, fast_policy());
        let error = request_error(provider.complete(&simple_request()).await);
        assert_eq!(error.to_string(), expected);
        let usage = provider.usage();
        assert_eq!((server.requests(), usage.requests), (1, 1));
        assert_eq!(usage.transient_retries, 0);
        assert_settled(&usage, reserved(&simple_request()));
    }
}

#[tokio::test]
async fn a_model_outside_the_allowed_list_is_denied_without_a_request() {
    let server = Server::start(vec![]).await;
    let provider = governed(&server, fast_policy());
    let mut request = simple_request();
    request.model = "other-model".into();
    let error = request_error(provider.complete(&request).await);
    assert!(matches!(error, ProviderError::ModelNotAllowed(model) if model == "other-model"));
    let usage = provider.usage();
    assert_eq!(server.requests(), 0);
    assert_eq!((usage.requests, usage.denied_requests), (0, 1));
}

#[tokio::test]
async fn a_stream_cut_before_output_is_retried() {
    let cut = Reply::Sse(vec![data(
        &json!({"choices": [{"delta": {"reasoning_content": "thinking"}}]}),
    )]);
    let server = Server::start(vec![cut, answer("done")]).await;
    let provider = governed(&server, fast_policy());
    let completion = provider.complete(&simple_request()).await.unwrap();
    assert_eq!(completion.text, "done");
    let usage = provider.usage();
    assert_eq!(usage.requests, 2);
    assert_eq!(usage.transient_retries, 1);
    assert_eq!(usage.requests_without_usage, 1);
    assert_eq!(usage.tokens_reported, 107);
    assert_settled(&usage, reserved(&simple_request()));
}

#[tokio::test]
async fn a_stream_cut_after_output_is_a_stream_failure_with_its_text() {
    let cut = Reply::Sse(vec![text_chunk("par"), text_chunk("tial")]);
    let server = Server::start(vec![cut]).await;
    let provider = governed(&server, fast_policy());
    match provider.complete(&simple_request()).await {
        Err(ChatFailure::Stream { message, text }) => {
            assert_eq!(message, INTERRUPTED_BEFORE_FINISH);
            assert_eq!(text, "partial");
        }
        other => panic!("expected a stream failure, got {other:?}"),
    }
    let usage = provider.usage();
    assert_eq!(usage.requests, 1);
    assert_eq!(usage.transient_retries, 0);
    assert_eq!(usage.requests_without_usage, 1);
    assert_settled(&usage, reserved(&simple_request()));
}

#[tokio::test]
async fn an_in_band_error_before_output_is_retried() {
    let error = Reply::Sse(vec![data(&json!({"error": {"message": "upstream reset"}}))]);
    let server = Server::start(vec![error, answer("ok")]).await;
    let provider = governed(&server, fast_policy());
    provider.complete(&simple_request()).await.unwrap();
    assert_eq!(provider.usage().transient_retries, 1);
}

#[tokio::test]
async fn a_content_filter_finish_is_not_retried() {
    let filtered = Reply::Sse(vec![finish_chunk("content_filter"), DONE.into()]);
    let server = Server::start(vec![filtered]).await;
    let provider = governed(&server, fast_policy());
    let error = request_error(provider.complete(&simple_request()).await);
    assert_eq!(
        error.to_string(),
        "Chat Completions stream interrupted with finish reason: content_filter"
    );
    assert_eq!(provider.usage().transient_retries, 0);
}

#[tokio::test]
async fn a_length_finish_is_a_max_tokens_completion() {
    let server = Server::start(vec![Reply::Sse(vec![
        text_chunk("long"),
        finish_chunk("length"),
        usage_chunk(10, 0, 5),
        DONE.into(),
    ])])
    .await;
    let completion = governed(&server, fast_policy())
        .complete(&simple_request())
        .await
        .unwrap();
    assert_eq!(completion.stop_reason, StopReason::MaxTokens);
}

#[tokio::test]
async fn retries_are_shared_between_opening_and_streaming() {
    let cut = || Reply::Sse(vec![]);
    let server = Server::start(vec![
        cut(),
        Reply::Status(500, "x", vec![]),
        cut(),
        Reply::Status(429, "", vec![("Retry-After", "0")]),
    ])
    .await;
    let policy = RetryPolicy {
        max_retries: 3,
        ..fast_policy()
    };
    let provider = governed(&server, policy);
    let error = request_error(provider.complete(&simple_request()).await);
    assert!(matches!(
        &error,
        ProviderError::RetriesExhausted(inner)
            if matches!(**inner, ProviderError::RateLimited { retry_after_ms: 0 })
    ));
    let usage = provider.usage();
    assert_eq!((usage.requests, usage.transient_retries), (4, 3));
    assert_settled(&usage, reserved(&simple_request()));
}

#[tokio::test]
async fn the_last_stream_error_is_returned_when_retries_are_used_up() {
    let server = Server::start(vec![Reply::Sse(vec![]), Reply::Sse(vec![])]).await;
    let policy = RetryPolicy {
        max_retries: 1,
        ..fast_policy()
    };
    let provider = governed(&server, policy);
    let error = request_error(provider.complete(&simple_request()).await);
    assert_eq!(error.to_string(), INTERRUPTED_BEFORE_FINISH);
    assert_eq!(provider.usage().requests, 2);
}

#[tokio::test]
async fn a_response_that_does_not_start_is_retried_then_fails() {
    let server = Server::start(vec![Reply::Silent, Reply::Silent]).await;
    let policy = RetryPolicy {
        max_retries: 1,
        start_timeout: Duration::from_millis(200),
        ..fast_policy()
    };
    let provider = governed(&server, policy);
    let error = request_error(provider.complete(&simple_request()).await);
    assert_eq!(
        error.to_string(),
        format!("request retry policy exhausted: network error: {REQUEST_DID_NOT_START}")
    );
    let usage = provider.usage();
    assert_eq!((usage.requests, usage.transient_retries), (2, 1));
    assert_settled(&usage, reserved(&simple_request()));
}

#[tokio::test]
async fn a_stream_that_never_ends_times_out_and_is_not_retried() {
    let server = Server::start(vec![Reply::StallAfter(vec![data(
        &json!({"choices": [{"delta": {"reasoning_content": "..."}}]}),
    )])])
    .await;
    let policy = RetryPolicy {
        stream_backstop: Duration::from_millis(300),
        ..fast_policy()
    };
    let provider = governed(&server, policy);
    let error = request_error(provider.complete(&simple_request()).await);
    assert_eq!(error.to_string(), REQUEST_STREAM_TIMED_OUT);
    let usage = provider.usage();
    assert_eq!((usage.requests, usage.transient_retries), (1, 0));
    assert_eq!(usage.requests_without_usage, 1);
    assert!(usage.provider_ms >= 300);
}

#[tokio::test]
async fn a_completion_without_usage_counts_as_unverified() {
    let server = Server::start(vec![Reply::Sse(vec![
        text_chunk("x"),
        finish_chunk("stop"),
        DONE.into(),
    ])])
    .await;
    let provider = governed(&server, fast_policy());
    let completion = provider.complete(&simple_request()).await.unwrap();
    assert_eq!(completion.usage, Usage::default());
    let usage = provider.usage();
    let reservation = reserved(&simple_request());
    assert_eq!(usage.requests_without_usage, 1);
    assert_eq!(usage.tokens_unverified, reservation);
    assert_eq!(usage.tokens_reported, 0);
    assert_settled(&usage, reservation);
}

#[tokio::test]
async fn usage_above_the_reservation_counts_as_overrun() {
    let server = Server::start(vec![Reply::Sse(vec![
        finish_chunk("stop"),
        usage_chunk(1_000_000, 0, 1),
        DONE.into(),
    ])])
    .await;
    let provider = governed(&server, fast_policy());
    provider.complete(&simple_request()).await.unwrap();
    let usage = provider.usage();
    let reservation = reserved(&simple_request());
    assert_eq!(usage.reservation_overrun_tokens, 1_000_001 - reservation);
    assert_eq!(usage.tokens_released, 0);
}

#[tokio::test]
async fn requests_in_flight_are_bounded() {
    let slow = || Reply::Slow(Duration::from_millis(100), vec![finish_chunk("stop")]);
    let server = Server::start(vec![slow(), slow(), slow()]).await;
    let provider = Arc::new(governed_with(&server, fast_policy(), 1, false, MODEL));
    let calls: Vec<_> = (0..3)
        .map(|_| {
            let provider = provider.clone();
            tokio::spawn(async move { provider.complete(&simple_request()).await })
        })
        .collect();
    for call in calls {
        call.await.unwrap().unwrap();
    }
    assert_eq!(server.peak.load(Ordering::SeqCst), 1);
    assert!(provider.usage().queue_ms >= 100);
}

#[tokio::test]
async fn a_priced_model_reports_a_cost_estimate() {
    let server = Server::start(vec![answer("ok")]).await;
    let provider = governed_with(&server, fast_policy(), 1, true, "gpt-6-luna");
    let mut request = simple_request();
    request.model = "gpt-6-luna".into();
    provider.complete(&request).await.unwrap();
    let usage = provider.usage();
    let expected = cost_usd("gpt-6-luna", &ANSWER_USAGE);
    assert_eq!(usage.unpriced_requests, 0);
    assert_eq!(usage.cost_reported_estimate_usd, Some(expected));
    assert_eq!(usage.estimated_cost_usd(), Some(expected));
    assert!(usage.cost_reserved_usd.abs() < f64::EPSILON);
}
