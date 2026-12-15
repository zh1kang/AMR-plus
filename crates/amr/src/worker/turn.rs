//! The turn loop: requests, tool execution, compaction, and what the worker
//! record captures (answer text, tool calls, reads, usage).

use std::collections::HashMap;
use std::sync::Arc;

use serde_json::Value;

use super::ToolExecutor;
use super::compact::{
    COMPACTION_REMINDER, Compaction, ContextPolicy, MAX_COMPACTION_FAILURES, Summarizer,
    compact_with_llm, needs_compaction,
};
use super::history::{History, assistant};
use super::meter::SpendMeter;
use crate::artifact::record::SourceRead;
use crate::error::ProviderError;
use crate::provider::{
    Block, ChatFailure, ChatProvider, ChatRequest, Message, StopReason, ToolCall, ToolChoice,
    Usage, pricing,
};
use crate::tool::ToolOutput;

/// Tool call names a record keeps.
const MAX_RECORDED_TOOL_CALLS: usize = 128;
/// Requests of the final no-tools turn.
const FINAL_TURN_REQUESTS: usize = 3;

/// How one instruction ended.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TurnEnd {
    /// The model answered without a tool call.
    Done,
    /// The model reached its output limit without answer text.
    OutputLimit,
    /// Every turn was used, or the model called a tool when tools were off.
    TurnLimit,
    /// The spend meter stopped the run at a turn boundary.
    Stopped,
    /// The request failed.
    Error(String),
}

impl TurnEnd {
    /// The outcome word of the artifacts.
    #[must_use]
    pub fn word(&self) -> &'static str {
        match self {
            Self::Done => "done",
            Self::OutputLimit => "max_tokens",
            Self::TurnLimit | Self::Stopped => "max_turns",
            Self::Error(_) => "error",
        }
    }
}

/// What the loop captures for the worker record.
#[derive(Debug, Default)]
pub struct Capture {
    /// Text since the last tool call or the last [`Engine::take_text`].
    pub text: String,
    /// Names of the first tool calls.
    pub tool_calls: Vec<String>,
    /// All tool calls.
    pub tool_call_count: usize,
    /// File reads.
    pub reads: Vec<SourceRead>,
    pending_reads: HashMap<String, String>,
    /// Usage of every reported request, compaction included.
    pub usage: Usage,
    /// Legacy price-table cost of every request.
    pub cost_usd: f64,
    /// The stream error of the last request, if any.
    pub stream_error: Option<String>,
}

impl Capture {
    fn tool_call_started(&mut self, call: &ToolCall) {
        self.tool_call_count += 1;
        if self.tool_calls.len() < MAX_RECORDED_TOOL_CALLS {
            self.tool_calls.push(call.name.clone());
        }
        self.text.clear();
        if call.name == "FileRead"
            && let Some(path) = call.input.get("file_path").and_then(Value::as_str)
        {
            self.pending_reads.insert(call.id.clone(), path.to_owned());
        }
    }

    fn tool_call_finished(&mut self, id: &str, output: &ToolOutput) {
        let Some(path) = self.pending_reads.remove(id) else {
            return;
        };
        let mut lines = output
            .content
            .lines()
            .filter_map(|line| line.split_once('\t')?.0.parse::<usize>().ok());
        let first_line = lines.next();
        let last_line = lines.next_back().or(first_line);
        self.reads.push(SourceRead {
            error: output.is_error,
            exact: true,
            first_line,
            last_line,
            path,
            returned_bytes: output.content.len(),
            truncated: output.content.to_ascii_lowercase().contains("truncated"),
        });
    }
}

/// Settings of one worker conversation.
pub struct EngineConfig {
    /// Model.
    pub model: String,
    /// System prompt.
    pub system: String,
    /// Reasoning effort of every request.
    pub reasoning_effort: Option<String>,
    /// Output limit each request asks for.
    pub max_tokens: u64,
    /// Requests per instruction.
    pub max_turns: usize,
    /// Keep the task message out of compaction summaries.
    pub keep_task: bool,
    /// Spend meter of a refinement.
    pub meter: Option<Arc<SpendMeter>>,
    /// When to compact.
    pub policy: ContextPolicy,
}

/// One worker conversation.
pub struct Engine<'a> {
    config: EngineConfig,
    provider: &'a dyn ChatProvider,
    tools: &'a dyn ToolExecutor,
    history: History,
    tools_disabled: bool,
    max_turns: usize,
    /// Requests started, over every instruction.
    pub turn_count: usize,
    /// Captured record data.
    pub capture: Capture,
}

impl<'a> Engine<'a> {
    /// A new conversation.
    #[must_use]
    pub fn new(
        config: EngineConfig,
        provider: &'a dyn ChatProvider,
        tools: &'a dyn ToolExecutor,
    ) -> Self {
        let max_turns = config.max_turns;
        Self {
            config,
            provider,
            tools,
            history: History::default(),
            tools_disabled: false,
            max_turns,
            turn_count: 0,
            capture: Capture::default(),
        }
    }

    /// The conversation so far.
    #[must_use]
    pub fn history(&self) -> &History {
        &self.history
    }

    /// Drain the captured text.
    pub fn take_text(&mut self) -> String {
        std::mem::take(&mut self.capture.text)
    }

    /// Turn tools off and allow a few requests for one final answer.
    pub fn disable_tools_for_final_turn(&mut self) {
        self.tools_disabled = true;
        self.max_turns = FINAL_TURN_REQUESTS;
    }

    fn record_usage(&mut self, usage: &Usage) {
        self.capture.cost_usd += pricing::cost_usd(&self.config.model, usage);
        self.capture.usage.add(usage);
        if let Some(meter) = &self.config.meter {
            meter.record(usage);
        }
    }

    fn meter_stopped(&self) -> bool {
        self.config
            .meter
            .as_ref()
            .is_some_and(|meter| meter.stopped())
    }

    /// Send `instruction` and run requests until the model answers, a limit
    /// is reached, or a request fails.
    pub async fn run_turn(&mut self, instruction: &str) -> TurnEnd {
        self.history.push_user_text(instruction);
        let mut compaction_failures = 0;
        let mut was_compacted = false;
        for turn in 0..self.max_turns {
            if turn > 0 && !self.tools_disabled && self.meter_stopped() {
                return TurnEnd::Stopped;
            }
            self.turn_count += 1;
            self.capture.stream_error = None;
            self.history.normalize();
            if compaction_failures < MAX_COMPACTION_FAILURES
                && needs_compaction(&self.history, &self.config.policy)
            {
                was_compacted |= self.compact(&mut compaction_failures).await;
            }
            if was_compacted {
                self.history.push_user_text(COMPACTION_REMINDER);
                was_compacted = false;
            }
            let request = ChatRequest {
                model: self.config.model.clone(),
                system: self.config.system.clone(),
                messages: self.history.messages(),
                tools: self.tools.schemas(),
                tool_choice: if self.tools_disabled {
                    ToolChoice::None
                } else {
                    ToolChoice::Auto
                },
                max_tokens: self.config.max_tokens,
                reasoning_effort: self.config.reasoning_effort.clone(),
            };
            let completion = match self.provider.complete(&request).await {
                Ok(completion) => completion,
                Err(ChatFailure::Request(error)) => {
                    if matches!(error, ProviderError::RequestTooLarge(_))
                        && self.history.microcompact(1) > 0
                    {
                        continue;
                    }
                    return TurnEnd::Error(error.to_string());
                }
                Err(ChatFailure::Stream { message, text }) => {
                    self.capture.text.push_str(&text);
                    self.history.push(assistant(Vec::new(), Usage::default()));
                    let too_long = message.contains("prompt is too long")
                        || message.contains("Prompt is too long");
                    self.capture.stream_error = Some(message);
                    if too_long && self.history.microcompact(1) > 0 {
                        continue;
                    }
                    return TurnEnd::Done;
                }
            };
            self.capture.text.push_str(&completion.text);
            let mut content = Vec::with_capacity(completion.tool_calls.len());
            for call in &completion.tool_calls {
                if !self.tools_disabled {
                    self.capture.tool_call_started(call);
                }
                content.push(Block::ToolUse {
                    id: call.id.clone(),
                    name: call.name.clone(),
                    input: call.input.clone(),
                });
            }
            self.history.push(assistant(content, completion.usage));
            self.record_usage(&completion.usage);
            if completion.stop_reason == StopReason::MaxTokens
                && completion.text.is_empty()
                && completion.tool_calls.is_empty()
            {
                return TurnEnd::OutputLimit;
            }
            if completion.tool_calls.is_empty() {
                return TurnEnd::Done;
            }
            if self.tools_disabled {
                return TurnEnd::TurnLimit;
            }
            for (id, _name, output) in self.tools.execute(&completion.tool_calls).await {
                self.capture.tool_call_finished(&id, &output);
                self.history.push(Message::User(vec![Block::ToolResult {
                    tool_use_id: id,
                    content: output.content,
                    is_error: output.is_error,
                }]));
            }
        }
        TurnEnd::TurnLimit
    }

    /// Clear old tool results, then summarize when still at the threshold.
    /// Returns whether a summary was made.
    async fn compact(&mut self, failures: &mut u32) -> bool {
        self.history.microcompact(5);
        if !needs_compaction(&self.history, &self.config.policy) {
            return false;
        }
        let summarizer = Summarizer {
            provider: self.provider,
            model: &self.config.model,
            reasoning_effort: self.config.reasoning_effort.as_deref(),
            max_tokens: self.config.max_tokens,
        };
        let keep = usize::from(self.config.keep_task);
        match compact_with_llm(&mut self.history, keep, &summarizer).await {
            Compaction::Compacted(usage) => {
                self.record_side_usage(&usage);
                *failures = 0;
                true
            }
            outcome => {
                *failures += 1;
                if let Compaction::Failed(usage) = outcome {
                    self.record_side_usage(&usage);
                }
                self.history.microcompact(2);
                false
            }
        }
    }

    fn record_side_usage(&mut self, usage: &Usage) {
        if usage.total() > 0 {
            self.record_usage(usage);
        }
    }
}
