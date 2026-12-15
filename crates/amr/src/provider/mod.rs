//! Model access: the conversation types, the provider trait the turn loop
//! calls, and the implementations.

use serde_json::Value;

use crate::error::ProviderError;

pub mod governed;
pub mod ledger;
pub mod openai;
pub mod pricing;

/// One block of a conversation message.
#[derive(Debug, Clone, PartialEq)]
pub enum Block {
    /// Text.
    Text(String),
    /// A tool call of the assistant.
    ToolUse {
        /// Call id.
        id: String,
        /// Tool name.
        name: String,
        /// Arguments; `{}` when the model sent something other than an object.
        input: Value,
    },
    /// The result of a tool call, sent back as user content.
    ToolResult {
        /// The call it answers.
        tool_use_id: String,
        /// Result text.
        content: String,
        /// Whether the tool failed.
        is_error: bool,
    },
}

/// One conversation message.
#[derive(Debug, Clone, PartialEq)]
pub enum Message {
    /// User content: task text, tool results, continuation prompts.
    User(Vec<Block>),
    /// Assistant content. Chat Completions answers keep only tool calls in
    /// the history; answer text is captured by the turn loop instead.
    Assistant {
        /// Blocks.
        content: Vec<Block>,
        /// Usage of the request that produced it.
        usage: Usage,
    },
}

/// Token usage of one request.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Usage {
    /// Uncached input tokens.
    pub input_tokens: u64,
    /// Output tokens, reasoning included.
    pub output_tokens: u64,
    /// Cached input tokens.
    pub cache_read_tokens: u64,
    /// Cache write tokens.
    pub cache_write_tokens: u64,
}

impl Usage {
    /// All tokens.
    #[must_use]
    pub fn total(&self) -> u64 {
        self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens
    }

    /// Add `other`.
    pub fn add(&mut self, other: &Usage) {
        self.input_tokens += other.input_tokens;
        self.output_tokens += other.output_tokens;
        self.cache_read_tokens += other.cache_read_tokens;
        self.cache_write_tokens += other.cache_write_tokens;
    }
}

/// A tool as the model sees it.
#[derive(Debug, Clone, PartialEq)]
pub struct ToolSchema {
    /// Name.
    pub name: String,
    /// Description.
    pub description: String,
    /// JSON schema of the arguments.
    pub input_schema: Value,
}

/// Whether the model may call tools.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ToolChoice {
    /// The model decides.
    Auto,
    /// The model must not call a tool. Tool schemas are still sent.
    None,
}

/// One model request.
#[derive(Debug, Clone, PartialEq)]
pub struct ChatRequest {
    /// Model id.
    pub model: String,
    /// System prompt.
    pub system: String,
    /// Conversation.
    pub messages: Vec<Message>,
    /// Tools; empty means the request has no `tools` field.
    pub tools: Vec<ToolSchema>,
    /// Tool choice, sent only with tools.
    pub tool_choice: ToolChoice,
    /// Output token limit as the caller asks it; the governed provider may
    /// replace it with the run's limit.
    pub max_tokens: u64,
    /// Reasoning effort, sent only when set.
    pub reasoning_effort: Option<String>,
}

/// Why the model stopped.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StopReason {
    /// The answer is complete.
    EndTurn,
    /// The model called tools.
    ToolUse,
    /// The output limit was reached.
    MaxTokens,
}

/// One tool call of a completion.
#[derive(Debug, Clone, PartialEq)]
pub struct ToolCall {
    /// Call id.
    pub id: String,
    /// Tool name.
    pub name: String,
    /// Arguments (`null` when the model sent invalid JSON).
    pub input: Value,
}

/// A finished model response.
#[derive(Debug, Clone, PartialEq)]
pub struct Completion {
    /// Answer text, reasoning text excluded.
    pub text: String,
    /// Tool calls in index order.
    pub tool_calls: Vec<ToolCall>,
    /// Why the model stopped.
    pub stop_reason: StopReason,
    /// Usage; all zero when the provider did not report it.
    pub usage: Usage,
}

/// A request that did not produce a completion.
#[derive(Debug, Clone)]
pub enum ChatFailure {
    /// The request failed before any output reached the caller.
    Request(ProviderError),
    /// The stream broke after output reached the caller; it is not retried.
    Stream {
        /// The stream error text.
        message: String,
        /// Answer text received before the error.
        text: String,
    },
}

/// The model access the turn loop uses.
#[async_trait::async_trait]
pub trait ChatProvider: Send + Sync {
    /// Send `request` and wait for the whole response.
    async fn complete(&self, request: &ChatRequest) -> Result<Completion, ChatFailure>;
}
