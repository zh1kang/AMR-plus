//! The conversation of one worker: normalization before each request, token
//! estimates, and the clearing of old tool results.

use std::collections::HashSet;

use serde_json::Value;

use crate::provider::{Block, Message, Usage};

/// Tool results that compaction may clear.
const COMPACTABLE_TOOLS: &[&str] = &["FileRead", "Bash", "Grep", "Glob", "FileEdit", "FileWrite"];
/// Text that replaces a cleared tool result.
const CLEARED_RESULT: &str = "[Old tool result cleared]";
/// Result text of a tool call that has no result.
const INTERRUPTED_RESULT: &str = "(tool execution was interrupted)";

/// One history entry. A marker records a compaction boundary; it is never
/// sent, but it counts in estimates and in where a pinned message starts.
#[derive(Debug, Clone, PartialEq)]
pub enum Entry {
    /// A compaction boundary with its text.
    Marker(String),
    /// A conversation message.
    Message(Message),
    /// The summary message of a compaction. It is user content.
    Summary(Vec<Block>),
}

impl Entry {
    fn user_blocks(&self) -> Option<&Vec<Block>> {
        match self {
            Self::Message(Message::User(blocks)) | Self::Summary(blocks) => Some(blocks),
            _ => None,
        }
    }
}

/// The conversation.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct History {
    /// Entries in order.
    pub entries: Vec<Entry>,
}

impl History {
    /// Append a user message with one text block.
    pub fn push_user_text(&mut self, text: &str) {
        self.entries
            .push(Entry::Message(Message::User(vec![Block::Text(
                text.to_owned(),
            )])));
    }

    /// Append a message.
    pub fn push(&mut self, message: Message) {
        self.entries.push(Entry::Message(message));
    }

    /// The messages a request sends.
    #[must_use]
    pub fn messages(&self) -> Vec<Message> {
        self.entries
            .iter()
            .filter_map(|entry| match entry {
                Entry::Message(message) => Some(message.clone()),
                Entry::Summary(blocks) => Some(Message::User(blocks.clone())),
                Entry::Marker(_) => None,
            })
            .collect()
    }

    /// The rules applied before every request: object tool inputs, a result
    /// for every tool call, no empty text blocks, no empty messages, and no
    /// two user messages in a row.
    pub fn normalize(&mut self) {
        self.sanitize_tool_inputs();
        self.pair_tool_results();
        self.strip_empty_blocks();
        self.entries.retain(|entry| match entry {
            Entry::Message(
                Message::User(blocks)
                | Message::Assistant {
                    content: blocks, ..
                },
            )
            | Entry::Summary(blocks) => !blocks.is_empty(),
            Entry::Marker(_) => true,
        });
        self.merge_user_messages();
    }

    fn sanitize_tool_inputs(&mut self) {
        for entry in &mut self.entries {
            let Entry::Message(Message::Assistant { content, .. }) = entry else {
                continue;
            };
            for block in content {
                let Block::ToolUse { input, .. } = block else {
                    continue;
                };
                if input.is_object() {
                    continue;
                }
                if let Value::String(text) = &input
                    && let Ok(parsed) = serde_json::from_str::<Value>(text)
                    && parsed.is_object()
                {
                    *input = parsed;
                    continue;
                }
                *input = Value::Object(serde_json::Map::new());
            }
        }
    }

    fn pair_tool_results(&mut self) {
        let mut seen = HashSet::new();
        let mut answered = HashSet::new();
        let mut pending = Vec::new();
        for entry in &mut self.entries {
            match entry {
                Entry::Message(Message::Assistant { content, .. }) => {
                    for block in content.iter() {
                        if let Block::ToolUse { id, .. } = block
                            && seen.insert(id.clone())
                        {
                            pending.push(id.clone());
                        }
                    }
                }
                Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) => {
                    blocks.retain(|block| {
                        let Block::ToolResult { tool_use_id, .. } = block else {
                            return true;
                        };
                        seen.contains(tool_use_id) && answered.insert(tool_use_id.clone())
                    });
                }
                Entry::Marker(_) => {}
            }
        }
        pending.retain(|id| !answered.contains(id));
        for id in pending {
            self.push(Message::User(vec![Block::ToolResult {
                tool_use_id: id,
                content: INTERRUPTED_RESULT.into(),
                is_error: true,
            }]));
        }
    }

    fn strip_empty_blocks(&mut self) {
        for entry in &mut self.entries {
            if let Entry::Message(
                Message::User(blocks)
                | Message::Assistant {
                    content: blocks, ..
                },
            )
            | Entry::Summary(blocks) = entry
            {
                blocks.retain(|block| !matches!(block, Block::Text(text) if text.is_empty()));
            }
        }
    }

    fn merge_user_messages(&mut self) {
        let mut index = 0;
        while index + 1 < self.entries.len() {
            let both_user = self.entries[index].user_blocks().is_some()
                && self.entries[index + 1].user_blocks().is_some();
            if !both_user {
                index += 1;
                continue;
            }
            let next = self.entries.remove(index + 1);
            let next_blocks = match next {
                Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) => blocks,
                _ => Vec::new(),
            };
            match &mut self.entries[index] {
                Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) => {
                    blocks.extend(next_blocks);
                }
                _ => {}
            }
        }
    }

    /// Estimated context tokens: the reported usage of the last assistant
    /// message plus an estimate of every later entry, or an estimate of all
    /// entries when no assistant message exists.
    #[must_use]
    pub fn context_tokens(&self) -> u64 {
        let last = self
            .entries
            .iter()
            .rposition(|entry| matches!(entry, Entry::Message(Message::Assistant { .. })));
        match last {
            Some(index) => {
                let reported = match &self.entries[index] {
                    Entry::Message(Message::Assistant { usage, .. }) => usage.total(),
                    _ => 0,
                };
                reported
                    + self.entries[index + 1..]
                        .iter()
                        .map(entry_tokens)
                        .sum::<u64>()
            }
            None => self.entries.iter().map(entry_tokens).sum(),
        }
    }

    /// Replace all but the newest `keep_recent` (at least 1) results of
    /// compactable tools with a placeholder. Returns the estimated tokens freed.
    pub fn microcompact(&mut self, keep_recent: usize) -> u64 {
        let keep_recent = keep_recent.max(1);
        let mut places = Vec::new();
        for (entry_index, entry) in self.entries.iter().enumerate() {
            if let Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) = entry {
                for (block_index, block) in blocks.iter().enumerate() {
                    if let Block::ToolResult { tool_use_id, .. } = block
                        && first_use_is_compactable(&self.entries, tool_use_id)
                    {
                        places.push((entry_index, block_index));
                    }
                }
            }
        }
        if places.len() <= keep_recent {
            return 0;
        }
        let clear = places.len() - keep_recent;
        let mut freed = 0;
        for &(entry_index, block_index) in &places[..clear] {
            if let Entry::Message(Message::User(blocks)) | Entry::Summary(blocks) =
                &mut self.entries[entry_index]
                && let Block::ToolResult { content, .. } = &mut blocks[block_index]
            {
                freed += estimate_tokens(content).saturating_sub(estimate_tokens(CLEARED_RESULT));
                *content = CLEARED_RESULT.into();
            }
        }
        freed
    }
}

/// Whether the first tool call with `id` names a compactable tool.
fn first_use_is_compactable(entries: &[Entry], id: &str) -> bool {
    entries
        .iter()
        .filter_map(|entry| match entry {
            Entry::Message(Message::Assistant { content, .. }) => Some(content),
            _ => None,
        })
        .flatten()
        .find_map(|block| match block {
            Block::ToolUse {
                id: use_id, name, ..
            } if use_id == id => Some(
                COMPACTABLE_TOOLS
                    .iter()
                    .any(|tool| tool.eq_ignore_ascii_case(name)),
            ),
            _ => None,
        })
        .unwrap_or(false)
}

/// Tokens of `text` at four bytes per token, rounded.
#[must_use]
pub fn estimate_tokens(text: &str) -> u64 {
    // `len / 4` rounded half up, the same as the float rounding it replaces.
    (text.len() as u64).saturating_add(2) / 4
}

fn block_tokens(block: &Block) -> u64 {
    match block {
        Block::Text(text) => estimate_tokens(text),
        Block::ToolUse { name, input, .. } => {
            estimate_tokens(name)
                + estimate_tokens(&serde_json::to_string(input).unwrap_or_default())
        }
        Block::ToolResult { content, .. } => estimate_tokens(content),
    }
}

/// Estimated tokens of one entry, with four tokens of overhead.
#[must_use]
pub fn entry_tokens(entry: &Entry) -> u64 {
    const OVERHEAD: u64 = 4;
    OVERHEAD
        + match entry {
            Entry::Marker(text) => estimate_tokens(text),
            Entry::Message(
                Message::User(blocks)
                | Message::Assistant {
                    content: blocks, ..
                },
            )
            | Entry::Summary(blocks) => blocks.iter().map(block_tokens).sum(),
        }
}

/// An assistant message.
#[must_use]
pub fn assistant(content: Vec<Block>, usage: Usage) -> Message {
    Message::Assistant { content, usage }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn tool_use(id: &str, name: &str, input: Value) -> Block {
        Block::ToolUse {
            id: id.into(),
            name: name.into(),
            input,
        }
    }

    fn result(id: &str, text: &str) -> Block {
        Block::ToolResult {
            tool_use_id: id.into(),
            content: text.into(),
            is_error: false,
        }
    }

    #[test]
    fn normalize_should_merge_results_and_a_following_prompt() {
        let mut history = History::default();
        history.push_user_text("task");
        history.push(assistant(
            vec![tool_use("a", "FileRead", json!(null))],
            Usage::default(),
        ));
        history.push(Message::User(vec![result("a", "x")]));
        history.push(assistant(vec![], Usage::default()));
        history.push_user_text("continue");
        history.normalize();
        assert_eq!(
            history.messages(),
            vec![
                Message::User(vec![Block::Text("task".into())]),
                assistant(vec![tool_use("a", "FileRead", json!({}))], Usage::default()),
                Message::User(vec![result("a", "x"), Block::Text("continue".into())]),
            ]
        );
    }

    #[test]
    fn normalize_should_answer_unpaired_calls_and_drop_orphan_results() {
        let mut history = History::default();
        history.push(Message::User(vec![
            result("ghost", "x"),
            Block::Text("t".into()),
        ]));
        history.push(assistant(
            vec![tool_use("a", "Grep", json!({}))],
            Usage::default(),
        ));
        history.normalize();
        let messages = history.messages();
        assert_eq!(messages[0], Message::User(vec![Block::Text("t".into())]));
        assert_eq!(
            messages[2],
            Message::User(vec![Block::ToolResult {
                tool_use_id: "a".into(),
                content: INTERRUPTED_RESULT.into(),
                is_error: true,
            }])
        );
    }

    #[test]
    fn microcompact_should_keep_the_newest_compactable_results() {
        let mut history = History::default();
        history.push_user_text("task");
        for id in ["1", "2", "3"] {
            history.push(assistant(
                vec![tool_use(id, "FileRead", json!({}))],
                Usage::default(),
            ));
            history.push(Message::User(vec![result(id, &"x".repeat(400))]));
        }
        history.push(assistant(
            vec![tool_use("4", "SourceInventory", json!({}))],
            Usage::default(),
        ));
        history.push(Message::User(vec![result("4", "inventory")]));
        assert_eq!(history.microcompact(2), 100 - 6);
        let texts: Vec<_> = history
            .messages()
            .into_iter()
            .filter_map(|message| match message {
                Message::User(blocks) => match &blocks[0] {
                    Block::ToolResult { content, .. } => Some(content.clone()),
                    _ => None,
                },
                Message::Assistant { .. } => None,
            })
            .collect();
        assert_eq!(texts[0], CLEARED_RESULT);
        assert_eq!(texts[1].len(), 400);
        assert_eq!(texts[3], "inventory");
    }

    #[test]
    fn context_tokens_should_start_from_the_last_reported_usage() {
        let mut history = History::default();
        history.push_user_text(&"x".repeat(4_000));
        let usage = Usage {
            input_tokens: 900,
            output_tokens: 100,
            ..Usage::default()
        };
        history.push(assistant(vec![], usage));
        history.push_user_text(&"y".repeat(40));
        assert_eq!(history.context_tokens(), 1_000 + 4 + 10);
    }
}
