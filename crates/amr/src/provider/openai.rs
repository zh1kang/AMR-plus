//! An OpenAI-compatible Chat Completions client: the request body, the HTTP
//! status mapping and the stream parser. It makes one attempt per call;
//! [`Governed`](super::governed::Governed) owns retries and usage.

use std::collections::{BTreeMap, VecDeque};
use std::fmt::Display;
use std::time::Duration;

use bytes::Bytes;
use futures::{Stream, StreamExt};
use reqwest::StatusCode;
use reqwest::header::{AUTHORIZATION, CONTENT_TYPE, HeaderMap, HeaderValue, RETRY_AFTER};
use serde_json::{Value, json};

use super::governed::{EventStream, StreamEvent, Upstream};
use super::{Block, ChatRequest, Completion, Message, StopReason, ToolCall, ToolChoice, Usage};
use crate::error::ProviderError;

/// Longest wait for a connection.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(30);
/// Longest silence while waiting for the response or the next part of its
/// body. A streamed reply has no total time limit here, so a long reasoning
/// reply is not cut off while it is still arriving.
const READ_IDLE_TIMEOUT: Duration = Duration::from_mins(5);
/// Longest wait for the rest of a body after its terminal event.
const DRAIN_TIMEOUT: Duration = Duration::from_millis(250);
/// Most bytes read after a terminal event before the connection is dropped.
const DRAIN_MAX_BYTES: usize = 64 * 1024;
/// The wait for a status 429 without a usable `Retry-After` header.
const DEFAULT_RETRY_AFTER_MS: u64 = 1000;

/// The error text of a stream that ends before a finish reason.
pub const INTERRUPTED_BEFORE_FINISH: &str =
    "Chat Completions stream interrupted before a finish reason";

/// A Chat Completions endpoint with a bearer key.
pub struct OpenAiChat {
    http: reqwest::Client,
    url: String,
    api_key: String,
}

impl std::fmt::Debug for OpenAiChat {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("OpenAiChat")
            .field("url", &self.url)
            .finish_non_exhaustive()
    }
}

impl OpenAiChat {
    /// A client for `{base_url}/chat/completions`. `api_key` is the value the
    /// caller read from the environment; it is only sent as the bearer token.
    pub fn new(base_url: &str, api_key: String) -> Result<Self, ProviderError> {
        let http = reqwest::Client::builder()
            .connect_timeout(CONNECT_TIMEOUT)
            .read_timeout(READ_IDLE_TIMEOUT)
            .build()
            .map_err(|error| ProviderError::Network(error.to_string()))?;
        Ok(Self {
            http,
            url: format!("{}/chat/completions", base_url.trim_end_matches('/')),
            api_key,
        })
    }
}

#[async_trait::async_trait]
impl Upstream for OpenAiChat {
    async fn open(&self, request: &ChatRequest) -> Result<EventStream, ProviderError> {
        let mut auth = HeaderValue::from_str(&format!("Bearer {}", self.api_key))
            .map_err(|error| ProviderError::Auth(error.to_string()))?;
        auth.set_sensitive(true);
        let response = self
            .http
            .post(&self.url)
            .header(AUTHORIZATION, auth)
            .header(CONTENT_TYPE, "application/json")
            .json(&request_body(request))
            .send()
            .await
            .map_err(|error| ProviderError::Network(error.to_string()))?;
        let status = response.status();
        if !status.is_success() {
            // `Retry-After` is read before the body consumes the response.
            let retry_after = retry_after_ms(response.headers(), DEFAULT_RETRY_AFTER_MS);
            let body = response.text().await.unwrap_or_default();
            // An endpoint or proxy may echo the request headers; the error
            // text reaches records and logs.
            let body = if self.api_key.is_empty() {
                body
            } else {
                body.replace(&self.api_key, "[redacted]")
            };
            return Err(status_error(status, body, retry_after));
        }
        Ok(chat_events(response.bytes_stream()))
    }
}

/// The error of a response with a status other than success. Only server
/// errors, rate limits and overload are worth another attempt; any other
/// client error is final.
fn status_error(status: StatusCode, body: String, retry_after_ms: u64) -> ProviderError {
    match status.as_u16() {
        401 | 403 => ProviderError::Auth(body),
        429 => ProviderError::RateLimited { retry_after_ms },
        529 => ProviderError::Overloaded,
        413 => ProviderError::RequestTooLarge(body),
        code @ 400..=499 => ProviderError::Rejected { status: code, body },
        _ => ProviderError::Network(format!("{status}: {body}")),
    }
}

/// `Retry-After` in delta seconds (integer or fractional) as milliseconds;
/// the HTTP-date form is not read.
fn retry_after_ms(headers: &HeaderMap, default_ms: u64) -> u64 {
    headers
        .get(RETRY_AFTER)
        .and_then(|value| value.to_str().ok())
        .and_then(|text| text.trim().parse::<f64>().ok())
        .filter(|seconds| *seconds >= 0.0)
        // The float-to-int cast saturates, which is the wanted bound for a
        // huge or infinite header value.
        .map_or(default_ms, |seconds| {
            #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)]
            let ms = (seconds * 1000.0) as u64;
            ms
        })
}

/// The JSON body of `request`. Object keys are sorted, so the bytes depend
/// only on the conversation; they decide provider cache hits.
#[must_use]
pub fn request_body(request: &ChatRequest) -> Value {
    let mut messages = Vec::new();
    if !request.system.is_empty() {
        messages.push(json!({"role": "system", "content": request.system}));
    }
    for message in &request.messages {
        match message {
            Message::User(blocks) => push_user_message(&mut messages, blocks),
            Message::Assistant { content, .. } => messages.push(assistant_message(content)),
        }
    }

    let mut body = json!({
        "model": request.model,
        "messages": messages,
        "stream": true,
        "stream_options": {"include_usage": true},
    });
    let model = request.model.to_lowercase();
    let token_field = if model.starts_with("o1")
        || model.starts_with("o3")
        || model.contains("gpt-5")
        || model.contains("gpt-4.1")
    {
        "max_completion_tokens"
    } else {
        "max_tokens"
    };
    body[token_field] = json!(request.max_tokens);
    if let Some(effort) = &request.reasoning_effort {
        body["reasoning_effort"] = json!(effort);
    }
    if !request.tools.is_empty() {
        let tools: Vec<Value> = request
            .tools
            .iter()
            .map(|tool| {
                json!({
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.input_schema,
                    }
                })
            })
            .collect();
        body["tools"] = Value::Array(tools);
        body["tool_choice"] = json!(match request.tool_choice {
            ToolChoice::Auto => "auto",
            ToolChoice::None => "none",
        });
    }
    body.sort_all_objects();
    body
}

/// A user message. Tool results become `tool` messages, and the other
/// blocks of the same message follow them as one user message.
fn push_user_message(messages: &mut Vec<Value>, blocks: &[Block]) {
    if let [Block::Text(text)] = blocks {
        messages.push(json!({"role": "user", "content": text}));
        return;
    }
    let mut tool_results = Vec::new();
    let mut other = Vec::new();
    for block in blocks {
        match block {
            Block::ToolResult {
                tool_use_id,
                content,
                ..
            } => tool_results.push(json!({
                "role": "tool",
                "tool_call_id": tool_use_id,
                "content": content,
            })),
            Block::Text(text) => other.push(json!({"type": "text", "text": text})),
            Block::ToolUse { name, input, .. } => other.push(json!({
                "type": "text",
                "text": format!("[Tool call: {name}({})]", sorted_json(input)),
            })),
        }
    }
    if tool_results.is_empty() {
        messages.push(json!({"role": "user", "content": other}));
        return;
    }
    messages.extend(tool_results);
    if !other.is_empty() {
        messages.push(json!({"role": "user", "content": other}));
    }
}

/// An assistant message: its joined text (never null) and its tool calls.
fn assistant_message(blocks: &[Block]) -> Value {
    let text: String = blocks
        .iter()
        .filter_map(|block| match block {
            Block::Text(text) => Some(text.as_str()),
            _ => None,
        })
        .collect();
    let tool_calls: Vec<Value> = blocks
        .iter()
        .filter_map(|block| match block {
            Block::ToolUse { id, name, input } => Some(json!({
                "id": id,
                "type": "function",
                "function": {"name": name, "arguments": sorted_json(input)},
            })),
            _ => None,
        })
        .collect();
    let mut message = json!({"role": "assistant", "content": text});
    if !tool_calls.is_empty() {
        message["tool_calls"] = Value::Array(tool_calls);
    }
    message
}

/// Compact JSON with sorted keys.
fn sorted_json(value: &Value) -> String {
    let mut value = value.clone();
    value.sort_all_objects();
    value.to_string()
}

/// The events of a Chat Completions body.
pub fn chat_events<S, E>(bytes: S) -> EventStream
where
    S: Stream<Item = Result<Bytes, E>> + Send + Unpin + 'static,
    E: Display + 'static,
{
    struct State<S> {
        bytes: Option<S>,
        parser: ChatStreamParser,
        pending: VecDeque<StreamEvent>,
    }
    let state = State {
        bytes: Some(bytes),
        parser: ChatStreamParser::default(),
        pending: VecDeque::new(),
    };
    Box::pin(futures::stream::unfold(state, |mut state| async move {
        loop {
            if let Some(event) = state.pending.pop_front() {
                return Some((event, state));
            }
            let bytes = state.bytes.as_mut()?;
            match bytes.next().await {
                Some(Ok(chunk)) => {
                    state.parser.feed(&chunk, &mut state.pending);
                    if state.parser.is_finished()
                        && let Some(rest) = state.bytes.take()
                    {
                        tokio::spawn(drain(rest));
                    }
                }
                Some(Err(error)) => {
                    state.bytes = None;
                    state
                        .pending
                        .push_back(StreamEvent::Error(error.to_string()));
                }
                None => {
                    state.bytes = None;
                    if let Some(event) = state.parser.finish() {
                        state.pending.push_back(event);
                    }
                }
            }
        }
    }))
}

/// Read a body to its end after the terminal event, so the connection
/// returns to the client's pool. The time and byte bounds drop the
/// connection instead.
async fn drain<S, E>(mut bytes: S)
where
    S: Stream<Item = Result<Bytes, E>> + Unpin,
{
    let read_rest = async {
        let mut read = 0usize;
        while let Some(Ok(chunk)) = bytes.next().await {
            read += chunk.len();
            if read > DRAIN_MAX_BYTES {
                return;
            }
        }
    };
    let _ = tokio::time::timeout(DRAIN_TIMEOUT, read_rest).await;
}

/// One tool call as its deltas arrive.
#[derive(Debug, Default)]
struct PendingCall {
    id: String,
    name: String,
    arguments: String,
}

/// The Chat Completions server-sent-event parser. Events are separated by a
/// blank line; only `data: ` lines are read. Reasoning deltas are not part
/// of the answer text.
#[derive(Debug, Default)]
pub struct ChatStreamParser {
    buffer: Vec<u8>,
    text: String,
    calls: BTreeMap<u64, PendingCall>,
    last_started: Option<u64>,
    stop_reason: Option<StopReason>,
    usage: Usage,
    finished: bool,
}

impl ChatStreamParser {
    /// Parse `chunk` and append the events it completes to `out`. After a
    /// terminal event the rest is ignored.
    pub fn feed(&mut self, chunk: &[u8], out: &mut VecDeque<StreamEvent>) {
        if self.finished {
            return;
        }
        self.buffer.extend_from_slice(chunk);
        while let Some(end) = self.buffer.windows(2).position(|pair| pair == b"\n\n") {
            let event: Vec<u8> = self.buffer.drain(..end + 2).collect();
            let event = String::from_utf8_lossy(&event[..end]);
            for data in event.lines().filter_map(|line| line.strip_prefix("data: ")) {
                if let Some(terminal) = self.data(data, out) {
                    self.finished = true;
                    out.push_back(terminal);
                    return;
                }
            }
        }
    }

    /// The terminal event of a body that ended without one, or `None` after
    /// a terminal event. A body that ends after a finish reason is complete.
    pub fn finish(&mut self) -> Option<StreamEvent> {
        if self.finished {
            return None;
        }
        self.finished = true;
        Some(self.end())
    }

    /// Whether a terminal event was produced.
    #[must_use]
    pub fn is_finished(&self) -> bool {
        self.finished
    }

    /// Handle one `data:` payload; a terminal event ends the stream.
    fn data(&mut self, data: &str, out: &mut VecDeque<StreamEvent>) -> Option<StreamEvent> {
        if data == "[DONE]" {
            return Some(self.end());
        }
        let Ok(parsed) = serde_json::from_str::<Value>(data) else {
            return None;
        };
        if let Some(message) = stream_error(&parsed) {
            return Some(StreamEvent::Error(format!(
                "Chat Completions stream interrupted: {message}"
            )));
        }
        // Usage rides on its own trailing chunk or on the finish chunk.
        merge_usage(&mut self.usage, &parsed);
        let choice = parsed.get("choices").and_then(|choices| choices.get(0))?;
        if let Some(delta) = choice.get("delta") {
            if let Some(content) = delta.get("content").and_then(Value::as_str)
                && !content.is_empty()
            {
                self.text.push_str(content);
                out.push_back(StreamEvent::Text(content.to_string()));
            }
            if let Some(calls) = delta.get("tool_calls").and_then(Value::as_array) {
                for call in calls {
                    self.tool_call_delta(call, out);
                }
            }
        }
        let finish = choice
            .get("finish_reason")
            .and_then(Value::as_str)
            .filter(|finish| !finish.is_empty())?;
        self.stop_reason = Some(match finish {
            "stop" => StopReason::EndTurn,
            "tool_calls" | "function_call" => StopReason::ToolUse,
            "length" => StopReason::MaxTokens,
            other => {
                return Some(StreamEvent::Error(format!(
                    "Chat Completions stream interrupted with finish reason: {other}"
                )));
            }
        });
        None
    }

    /// Add one tool-call delta to the call its `index` names. A delta
    /// without an index continues the last call, or starts one when it names
    /// a function.
    fn tool_call_delta(&mut self, delta: &Value, out: &mut VecDeque<StreamEvent>) {
        let Some(function) = delta.get("function") else {
            return;
        };
        let name = function.get("name").and_then(Value::as_str);
        let next_index = || {
            self.calls
                .last_key_value()
                .map_or(0, |(index, _)| index.saturating_add(1))
        };
        let index = match (delta.get("index").and_then(Value::as_u64), name) {
            (Some(index), _) => index,
            (None, Some(_)) => next_index(),
            (None, None) => self.last_started.unwrap_or_else(next_index),
        };
        if name.is_some() && self.last_started != Some(index) {
            // The previous call is finished, which is the point where a
            // streaming caller first sees a tool call.
            if self
                .last_started
                .and_then(|last| self.calls.get(&last))
                .is_some_and(|last| !last.id.is_empty() && !last.arguments.is_empty())
            {
                out.push_back(StreamEvent::ToolCall);
            }
            self.last_started = Some(index);
        }
        let call = self.calls.entry(index).or_default();
        if let Some(name) = name
            && call.name.is_empty()
        {
            call.name = name.to_string();
        }
        if let Some(id) = delta.get("id").and_then(Value::as_str)
            && call.id.is_empty()
        {
            call.id = id.to_string();
        }
        if let Some(arguments) = function.get("arguments").and_then(Value::as_str) {
            call.arguments.push_str(arguments);
        }
    }

    /// The end of the stream: a completion when a finish reason was seen.
    fn end(&mut self) -> StreamEvent {
        let Some(stop_reason) = self.stop_reason else {
            return StreamEvent::Error(INTERRUPTED_BEFORE_FINISH.to_string());
        };
        // A call without an id cannot be answered, so it is dropped.
        let tool_calls = std::mem::take(&mut self.calls)
            .into_values()
            .filter(|call| !call.id.is_empty())
            .map(|call| ToolCall {
                input: serde_json::from_str(&call.arguments).unwrap_or(Value::Null),
                id: call.id,
                name: call.name,
            })
            .collect();
        StreamEvent::Done(Completion {
            text: std::mem::take(&mut self.text),
            tool_calls,
            stop_reason,
            usage: self.usage,
        })
    }
}

/// The message of an in-band `error` object.
fn stream_error(parsed: &Value) -> Option<String> {
    let error = parsed.get("error").filter(|value| !value.is_null())?;
    Some(
        error
            .get("message")
            .and_then(Value::as_str)
            .or_else(|| error.as_str())
            .map_or_else(|| error.to_string(), str::to_owned),
    )
}

/// Merge the `usage` object of one chunk. Cached tokens are a subset of the
/// prompt tokens, so they are taken out of the uncached input.
fn merge_usage(usage: &mut Usage, parsed: &Value) {
    let Some(reported) = parsed.get("usage").filter(|value| !value.is_null()) else {
        return;
    };
    if let Some(output) = reported.get("completion_tokens").and_then(Value::as_u64) {
        usage.output_tokens = output;
    }
    let cached = reported
        .get("prompt_tokens_details")
        .and_then(|details| details.get("cached_tokens"))
        .and_then(Value::as_u64)
        .unwrap_or(0);
    if let Some(prompt) = reported.get("prompt_tokens").and_then(Value::as_u64) {
        usage.input_tokens = prompt.saturating_sub(cached);
    }
    if cached > 0 {
        usage.cache_read_tokens = cached;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parse(chunks: &[&str]) -> Vec<StreamEvent> {
        let mut parser = ChatStreamParser::default();
        let mut out = VecDeque::new();
        for chunk in chunks {
            parser.feed(chunk.as_bytes(), &mut out);
        }
        out.extend(parser.finish());
        out.into()
    }

    fn done(events: &[StreamEvent]) -> &Completion {
        match events.last() {
            Some(StreamEvent::Done(completion)) => completion,
            other => panic!("expected a completion, got {other:?}"),
        }
    }

    #[test]
    fn done_without_finish_reason_is_an_error() {
        let events = parse(&[
            "data: {\"choices\":[{\"delta\":{\"content\":\"a\"}}]}\n\n",
            "data: [DONE]\n\n",
        ]);
        assert_eq!(
            events,
            [
                StreamEvent::Text("a".into()),
                StreamEvent::Error(INTERRUPTED_BEFORE_FINISH.into())
            ]
        );
    }

    #[test]
    fn a_body_that_ends_after_a_finish_reason_is_complete() {
        let events = parse(&[
            "data: {\"choices\":[{\"delta\":{\"content\":\"a\"},\"finish_reason\":\"stop\"}]}\n\n",
        ]);
        assert_eq!(done(&events).stop_reason, StopReason::EndTurn);
    }

    #[test]
    fn in_band_errors_and_unknown_finish_reasons_end_the_stream() {
        let events = parse(&["data: {\"error\":{\"message\":\"boom\"}}\n\n"]);
        assert_eq!(
            events,
            [StreamEvent::Error(
                "Chat Completions stream interrupted: boom".into()
            )]
        );
        let events = parse(&[
            "data: {\"choices\":[{\"delta\":{},\"finish_reason\":\"content_filter\"}]}\n\ndata: [DONE]\n\n",
        ]);
        assert_eq!(
            events,
            [StreamEvent::Error(
                "Chat Completions stream interrupted with finish reason: content_filter".into()
            )]
        );
    }

    #[test]
    fn reasoning_text_is_not_answer_text() {
        let events = parse(&[
            "data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"think\"}}]}\n\n",
            "data: {\"choices\":[{\"delta\":{\"content\":\"answer\"},\"finish_reason\":\"stop\"}]}\n\ndata: [DONE]\n\n",
        ]);
        assert_eq!(done(&events).text, "answer");
    }

    #[test]
    fn usage_splits_cached_tokens_out_of_the_prompt() {
        let events = parse(&[
            "data: {\"choices\":[{\"delta\":{},\"finish_reason\":\"stop\"}]}\n\n",
            "data: {\"choices\":[],\"usage\":{\"prompt_tokens\":100,\"completion_tokens\":7,\"prompt_tokens_details\":{\"cached_tokens\":40}}}\n\n",
            "data: [DONE]\n\n",
        ]);
        assert_eq!(
            done(&events).usage,
            Usage {
                input_tokens: 60,
                output_tokens: 7,
                cache_read_tokens: 40,
                cache_write_tokens: 0,
            }
        );
    }

    #[test]
    fn an_event_split_across_chunks_and_inside_a_character_is_parsed() {
        let body = "data: {\"choices\":[{\"delta\":{\"content\":\"é\"},\"finish_reason\":\"stop\"}]}\n\ndata: [DONE]\n\n";
        let split = body.find('é').unwrap() + 1;
        let bytes = body.as_bytes();
        let mut parser = ChatStreamParser::default();
        let mut out = VecDeque::new();
        parser.feed(&bytes[..split], &mut out);
        parser.feed(&bytes[split..], &mut out);
        let events: Vec<StreamEvent> = out.into();
        assert_eq!(done(&events).text, "é");
    }

    #[test]
    fn invalid_arguments_become_null_and_calls_without_an_id_are_dropped() {
        let events = parse(&[
            "data: {\"choices\":[{\"delta\":{\"tool_calls\":[{\"index\":0,\"id\":\"a\",\"function\":{\"name\":\"Read\",\"arguments\":\"{oops\"}}]}}]}\n\n",
            "data: {\"choices\":[{\"delta\":{\"tool_calls\":[{\"index\":1,\"function\":{\"name\":\"Grep\",\"arguments\":\"{}\"}}]},\"finish_reason\":\"tool_calls\"}]}\n\n",
        ]);
        let completion = done(&events);
        assert_eq!(completion.stop_reason, StopReason::ToolUse);
        assert_eq!(
            completion.tool_calls,
            [ToolCall {
                id: "a".into(),
                name: "Read".into(),
                input: Value::Null
            }]
        );
    }

    #[test]
    fn status_mapping_keeps_server_errors_retryable_and_rejects_client_errors() {
        let body = || "nope".to_string();
        assert!(matches!(
            status_error(StatusCode::UNAUTHORIZED, body(), 0),
            ProviderError::Auth(_)
        ));
        assert!(matches!(
            status_error(StatusCode::BAD_REQUEST, body(), 0),
            ProviderError::Rejected { status: 400, .. }
        ));
        assert_eq!(
            status_error(StatusCode::INTERNAL_SERVER_ERROR, body(), 0).to_string(),
            "network error: 500 Internal Server Error: nope"
        );
    }

    #[test]
    fn retry_after_reads_fractional_seconds() {
        let mut headers = HeaderMap::new();
        assert_eq!(retry_after_ms(&headers, 1000), 1000);
        headers.insert(RETRY_AFTER, HeaderValue::from_static("1.5"));
        assert_eq!(retry_after_ms(&headers, 1000), 1500);
        headers.insert(RETRY_AFTER, HeaderValue::from_static("-1"));
        assert_eq!(retry_after_ms(&headers, 1000), 1000);
    }
}
