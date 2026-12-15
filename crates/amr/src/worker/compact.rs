//! Context compaction: when the estimated context reaches the threshold of
//! the model, old tool results are cleared, then older messages are
//! summarized by one model request, with the task message pinned.

use super::history::{Entry, History, entry_tokens, estimate_tokens};
use crate::provider::{Block, ChatProvider, ChatRequest, Message, ToolChoice, Usage};

/// Output tokens kept free below the window when the model's own output
/// reservation is larger.
const SUMMARY_OUTPUT_CAP: u64 = 20_000;
/// Tokens below the effective window at which compaction starts.
const AUTOCOMPACT_BUFFER: u64 = 13_000;
/// Failed compactions after which the run stops trying.
pub const MAX_COMPACTION_FAILURES: u32 = 3;

const SUMMARIZER_SYSTEM: &str = "You are a conversation summarizer. Produce a concise summary preserving key decisions, file changes, and important context. Do not use tools.";
const SUMMARY_PREFIX: &str = "[Conversation compacted. Prior context summary:]";
const SUMMARY_TEMPLATE: &str = "\
Summarize the conversation below so work can continue without the original \
history. Preserve information faithfully — do not invent progress. Use exactly \
these sections, each on its own line, omitting none (write \"(none)\" if empty):
## Goal
What the user is ultimately trying to accomplish.
## Constraints
Requirements, preferences, and rules stated by the user.
## Progress
What has been done so far, including outcomes.
## Decisions
Choices made and the reasoning behind them.
## Next steps
Concrete remaining work, in order.
## Files
Files created or modified, with a one-line note on each.";

/// The user message sent once after a compaction.
pub const COMPACTION_REMINDER: &str = "<system-reminder>Context was automatically compacted. Earlier messages were summarized. If you need details from before compaction, ask the user or re-read the relevant files.</system-reminder>";

/// When a conversation is compacted, by model.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ContextPolicy {
    /// Context window in tokens.
    pub window: u64,
    /// Output tokens reserved below the window.
    pub output_reserve: u64,
}

impl ContextPolicy {
    /// The policy of `model`, by the substrings of its name.
    #[must_use]
    pub fn for_model(model: &str) -> Self {
        let lower = model.to_lowercase();
        let window = if lower.contains("1m") || lower.contains("1000k") {
            1_000_000
        } else if ["opus", "sonnet", "haiku"]
            .iter()
            .any(|name| lower.contains(name))
        {
            200_000
        } else if lower.contains("gpt-4") {
            128_000
        } else if lower.contains("gpt-3.5") {
            16_384
        } else if lower.contains("deepseek-v4") {
            // Sail refuses request bodies above about 16 MB before the model's
            // own limit; compacting from this size stays below it.
            262_144
        } else {
            128_000
        };
        let output_reserve =
            if lower.contains("haiku") && !lower.contains("opus") && !lower.contains("sonnet") {
                8_192
            } else {
                16_384
            };
        Self {
            window,
            output_reserve,
        }
    }

    /// Estimated context tokens at which compaction starts.
    #[must_use]
    pub fn threshold(&self) -> u64 {
        self.window
            .saturating_sub(self.output_reserve.min(SUMMARY_OUTPUT_CAP))
            .saturating_sub(AUTOCOMPACT_BUFFER)
    }
}

/// The result of one summary compaction.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Compaction {
    /// Older entries were replaced by a summary.
    Compacted(Usage),
    /// The summary request failed or returned nothing.
    Failed(Usage),
    /// Too little history to summarize.
    Skipped,
}

/// The settings of the summary request.
pub struct Summarizer<'a> {
    /// Provider.
    pub provider: &'a dyn ChatProvider,
    /// Model.
    pub model: &'a str,
    /// Reasoning effort of the worker, which every request of the run uses.
    pub reasoning_effort: Option<&'a str>,
    /// Output limit: the run's limit, as for every other request.
    pub max_tokens: u64,
}

/// Summarize older history, keeping the first `keep_leading` messages after
/// the boundary in place. The summary joins the last kept message, so the
/// conversation still alternates.
pub async fn compact_with_llm(
    history: &mut History,
    keep_leading: usize,
    summarizer: &Summarizer<'_>,
) -> Compaction {
    if keep_leading == 0 {
        return compact_tail(&mut history.entries, summarizer).await;
    }
    let original = history.entries.clone();
    let entries = &mut history.entries;
    let start = entries
        .iter()
        .take_while(|entry| matches!(entry, Entry::Marker(_)))
        .count();
    let end = (start + keep_leading).min(entries.len());
    let mut pinned: Vec<Entry> = entries.drain(start..end).collect();
    if let Some(blocks) = pinned.last_mut().and_then(user_blocks_mut)
        && let Some(at) = blocks.iter().position(is_summary_block)
        && at > 0
    {
        let earlier = blocks.split_off(at);
        entries.insert(start, Entry::Summary(earlier));
    }
    let outcome = compact_tail(entries, summarizer).await;
    if !matches!(outcome, Compaction::Compacted(_)) {
        history.entries = original;
        return outcome;
    }
    let mut rest = entries.split_off(1);
    let joins = pinned.last_mut().and_then(user_blocks_mut).is_some()
        && matches!(rest.first(), Some(Entry::Summary(_)));
    if joins
        && let Entry::Summary(summary) = rest.remove(0)
        && let Some(blocks) = pinned.last_mut().and_then(user_blocks_mut)
    {
        blocks.extend(summary);
    }
    entries.append(&mut pinned);
    entries.append(&mut rest);
    outcome
}

fn user_blocks_mut(entry: &mut Entry) -> Option<&mut Vec<Block>> {
    match entry {
        Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) => Some(blocks),
        _ => None,
    }
}

fn is_summary_block(block: &Block) -> bool {
    matches!(block, Block::Text(text) if text.starts_with(SUMMARY_PREFIX))
}

async fn compact_tail(entries: &mut Vec<Entry>, summarizer: &Summarizer<'_>) -> Compaction {
    if entries.len() < 4 {
        return Compaction::Skipped;
    }
    let split = entries.len().saturating_sub(keep_count(entries));
    let split = widen_for_tool_pairs(entries, split);
    if split < 2 {
        return Compaction::Skipped;
    }
    let request = ChatRequest {
        model: summarizer.model.to_owned(),
        system: SUMMARIZER_SYSTEM.into(),
        messages: vec![Message::User(vec![Block::Text(summary_prompt(
            &entries[..split],
        ))])],
        tools: Vec::new(),
        tool_choice: ToolChoice::Auto,
        max_tokens: summarizer.max_tokens,
        reasoning_effort: summarizer.reasoning_effort.map(str::to_owned),
    };
    let Ok(completion) = summarizer.provider.complete(&request).await else {
        return Compaction::Failed(Usage::default());
    };
    if completion.text.is_empty() {
        return Compaction::Failed(completion.usage);
    }
    let kept = entries.split_off(split);
    entries.clear();
    entries.push(Entry::Marker(format!(
        "[Conversation compacted. Summary: {}]",
        completion.text
    )));
    entries.push(Entry::Summary(vec![Block::Text(format!(
        "{SUMMARY_PREFIX}\n\n{}",
        completion.text
    ))]));
    entries.extend(kept);
    Compaction::Compacted(completion.usage)
}

/// The summarizer prompt: the template, then the text of every user and
/// assistant message. Tool calls and results are left out.
fn summary_prompt(entries: &[Entry]) -> String {
    let mut context = String::new();
    for entry in entries {
        let (label, blocks) = match entry {
            Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) => ("User: ", blocks),
            Entry::Message(Message::Assistant { content, .. }) => ("Assistant: ", content),
            Entry::Marker(_) => continue,
        };
        context.push_str(label);
        for block in blocks {
            if let Block::Text(text) = block {
                context.push_str(text);
            }
        }
        context.push('\n');
    }
    format!("{SUMMARY_TEMPLATE}\n\n---\n\n{context}")
}

/// Move the cut back until no kept tool result answers a summarized call.
fn widen_for_tool_pairs(entries: &[Entry], mut split: usize) -> usize {
    while split > 0 {
        let head_calls: std::collections::HashSet<&str> = entries[..split]
            .iter()
            .filter_map(|entry| match entry {
                Entry::Message(Message::Assistant { content, .. }) => Some(content),
                _ => None,
            })
            .flatten()
            .filter_map(|block| match block {
                Block::ToolUse { id, .. } => Some(id.as_str()),
                _ => None,
            })
            .collect();
        let splits_pair = entries[split..].iter().any(|entry| match entry {
            Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) => {
                blocks.iter().any(|block| {
                    matches!(block, Block::ToolResult { tool_use_id, .. } if head_calls.contains(tool_use_id.as_str()))
                })
            }
            _ => false,
        });
        if !splits_pair {
            break;
        }
        split -= 1;
    }
    split
}

/// Recent entries to keep: at least five with text and 10,000 estimated
/// tokens, or 40,000 tokens, whichever comes first from the end.
fn keep_count(entries: &[Entry]) -> usize {
    const MIN_TEXT_MESSAGES: usize = 5;
    const MIN_TOKENS: u64 = 10_000;
    const MAX_TOKENS: u64 = 40_000;
    let mut count = 0;
    let mut text_count = 0;
    let mut tokens = 0;
    for entry in entries.iter().rev() {
        tokens += entry_tokens(entry);
        count += 1;
        let has_text = match entry {
            Entry::Message(
                Message::User(blocks)
                | Message::Assistant {
                    content: blocks, ..
                },
            )
            | Entry::Summary(blocks) => blocks.iter().any(|block| matches!(block, Block::Text(_))),
            Entry::Marker(_) => false,
        };
        if has_text {
            text_count += 1;
        }
        if (text_count >= MIN_TEXT_MESSAGES && tokens >= MIN_TOKENS) || tokens >= MAX_TOKENS {
            break;
        }
    }
    count
}

/// Whether the history is at or above the policy threshold.
#[must_use]
pub fn needs_compaction(history: &History, policy: &ContextPolicy) -> bool {
    history.context_tokens() >= policy.threshold()
}

/// Estimated tokens of `text`; re-exported for callers that log sizes.
#[must_use]
pub fn tokens_of(text: &str) -> u64 {
    estimate_tokens(text)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::provider::{ChatFailure, Completion, StopReason};
    use std::sync::Mutex;

    struct Fixed {
        reply: Result<String, ()>,
        seen: Mutex<Vec<ChatRequest>>,
    }

    #[async_trait::async_trait]
    impl ChatProvider for Fixed {
        async fn complete(&self, request: &ChatRequest) -> Result<Completion, ChatFailure> {
            self.seen.lock().unwrap().push(request.clone());
            match &self.reply {
                Ok(text) => Ok(Completion {
                    text: text.clone(),
                    tool_calls: vec![],
                    stop_reason: StopReason::EndTurn,
                    usage: Usage {
                        input_tokens: 7,
                        ..Usage::default()
                    },
                }),
                Err(()) => Err(ChatFailure::Stream {
                    message: "x".into(),
                    text: String::new(),
                }),
            }
        }
    }

    fn long_history() -> History {
        let mut history = History::default();
        history.push_user_text("the task");
        for index in 0..12 {
            history.push(Message::Assistant {
                content: vec![Block::ToolUse {
                    id: format!("c{index}"),
                    name: "FileRead".into(),
                    input: serde_json::json!({}),
                }],
                usage: Usage::default(),
            });
            history.push(Message::User(vec![Block::ToolResult {
                tool_use_id: format!("c{index}"),
                content: "x".repeat(20_000),
                is_error: false,
            }]));
        }
        history
    }

    #[test]
    fn deepseek_threshold_should_match_the_old_value() {
        let policy = ContextPolicy::for_model("deepseek-ai/DeepSeek-V4.1-Flash-1017");
        assert_eq!(policy.threshold(), 232_760);
        assert_eq!(ContextPolicy::for_model("other").threshold(), 98_616);
    }

    #[tokio::test]
    async fn compaction_should_pin_the_task_and_join_the_summary_to_it() {
        let provider = Fixed {
            reply: Ok("S".into()),
            seen: Mutex::new(vec![]),
        };
        let summarizer = Summarizer {
            provider: &provider,
            model: "m",
            reasoning_effort: Some("high"),
            max_tokens: 65_536,
        };
        let mut history = long_history();
        let outcome = compact_with_llm(&mut history, 1, &summarizer).await;
        assert!(matches!(outcome, Compaction::Compacted(_)));
        assert!(matches!(history.entries[0], Entry::Marker(_)));
        let Entry::Message(Message::User(task)) = &history.entries[1] else {
            panic!("task message expected");
        };
        assert_eq!(task[0], Block::Text("the task".into()));
        assert_eq!(task[1], Block::Text(format!("{SUMMARY_PREFIX}\n\nS")));
        let request = &provider.seen.lock().unwrap()[0];
        assert_eq!(request.reasoning_effort.as_deref(), Some("high"));
        let Message::User(blocks) = &request.messages[0] else {
            panic!("user message expected");
        };
        let Block::Text(prompt) = &blocks[0] else {
            panic!("text expected");
        };
        // The pinned task is not summarized; tool calls and results add no text.
        assert!(!prompt.contains("the task"));
        assert!(prompt.ends_with("---\n\nAssistant: \nUser: \nAssistant: \nUser: \nAssistant: \nUser: \nAssistant: \nUser: \n"), "{prompt}");
    }

    #[tokio::test]
    async fn failed_compaction_should_restore_the_history() {
        let provider = Fixed {
            reply: Err(()),
            seen: Mutex::new(vec![]),
        };
        let summarizer = Summarizer {
            provider: &provider,
            model: "m",
            reasoning_effort: None,
            max_tokens: 65_536,
        };
        let mut history = long_history();
        let before = history.clone();
        assert_eq!(
            compact_with_llm(&mut history, 1, &summarizer).await,
            Compaction::Failed(Usage::default())
        );
        assert_eq!(history, before);
    }
}
