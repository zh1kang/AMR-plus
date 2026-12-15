//! Usage accounting of a run: one reservation per request attempt, settled
//! by the usage the provider reports, and the `budget.json` record.

use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Instant;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::pricing::cost_usd;
use super::{Block, ChatRequest, Message, ToolSchema, Usage};

/// Bytes added to every reservation for the request envelope.
const RESERVATION_OVERHEAD_BYTES: u64 = 512;

/// The `limits` object of `budget.json`. Key order is alphabetical, as the
/// record has always been written.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct BudgetLimits {
    /// Dollar cap; completion scans have none.
    pub dollars: Option<f64>,
    /// Model requests open at once.
    pub max_in_flight: usize,
    /// The output token limit of every request.
    pub output_per_request: u64,
    /// Request cap; 0 is none.
    pub requests: u64,
    /// Time cap in seconds; 0 is none.
    pub seconds: u64,
    /// Token cap; 0 is none.
    pub tokens: u64,
}

impl BudgetLimits {
    /// The limits of a completion scan: no token, request, time or dollar
    /// cap, only the output limit and the concurrency.
    #[must_use]
    pub fn completion(output_per_request: u64, max_in_flight: usize) -> Self {
        Self {
            dollars: None,
            max_in_flight,
            output_per_request,
            requests: 0,
            seconds: 0,
            tokens: 0,
        }
    }
}

/// The `usage` object of `budget.json`. Every request attempt counts once
/// in `requests`. Key order is alphabetical.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct BudgetUsage {
    /// Time spent waiting between attempts.
    pub backoff_ms: u64,
    /// Legacy price-table cost of the reported usage of priced requests;
    /// `null` until a priced request reports usage.
    pub cost_reported_estimate_usd: Option<f64>,
    /// Reserved dollars of attempts still open.
    pub cost_reserved_usd: f64,
    /// Reserved dollars of attempts that ended without usage.
    pub cost_unverified_usd: f64,
    /// Attempts refused before they were sent.
    pub denied_requests: u64,
    /// Time from sending an attempt to its end.
    pub provider_ms: u64,
    /// Time waiting for a request slot.
    pub queue_ms: u64,
    /// Attempts sent.
    pub requests: u64,
    /// Attempts that ended without reported usage.
    pub requests_without_usage: u64,
    /// Reported tokens above the reservation, summed over attempts.
    pub reservation_overrun_tokens: u64,
    /// Reserved tokens that the reported usage did not use.
    pub tokens_released: u64,
    /// Tokens the provider reported.
    pub tokens_reported: u64,
    /// Reserved tokens of attempts still open.
    pub tokens_reserved: u64,
    /// Reserved tokens of attempts that ended without usage.
    pub tokens_unverified: u64,
    /// Attempts repeated after a transient failure.
    pub transient_retries: u64,
    /// Attempts with no reservation price.
    pub unpriced_requests: u64,
}

impl BudgetUsage {
    /// The scan cost estimate: the reported estimate, but only when every
    /// attempt reported usage and had a price.
    #[must_use]
    pub fn estimated_cost_usd(&self) -> Option<f64> {
        (self.requests_without_usage == 0 && self.unpriced_requests == 0)
            .then_some(self.cost_reported_estimate_usd)
            .flatten()
    }
}

/// The `budget.json` record.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BudgetRecord {
    /// The run's limits.
    pub limits: BudgetLimits,
    /// What the run used.
    pub usage: BudgetUsage,
}

impl BudgetRecord {
    /// Whether the provider refused a request or a limit was passed.
    #[must_use]
    pub fn exceeded(&self) -> bool {
        (self.limits.tokens > 0 && self.usage.tokens_reported > self.limits.tokens)
            || self.usage.denied_requests > 0
            || self.limits.dollars.is_some_and(|limit| {
                self.usage
                    .cost_reported_estimate_usd
                    .is_some_and(|cost| cost > limit)
            })
    }
}

/// The shared usage totals of one run.
#[derive(Debug, Default)]
pub struct UsageLedger {
    usage: Mutex<BudgetUsage>,
}

impl UsageLedger {
    /// A copy of the totals.
    #[must_use]
    pub fn snapshot(&self) -> BudgetUsage {
        self.lock().clone()
    }

    pub(crate) fn lock(&self) -> MutexGuard<'_, BudgetUsage> {
        // The totals stay consistent under a panic in another holder: every
        // update is a few additions.
        self.usage.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// Count a refused attempt.
    pub(crate) fn deny(&self) {
        self.lock().denied_requests += 1;
    }

    /// Open one attempt of `request` with `tokens` reserved at `price`
    /// dollars per token.
    pub(crate) fn reserve(&self, model: &str, tokens: u64, price: Option<f64>) -> Attempt<'_> {
        let cost = price.map_or(0.0, |price| tokens as f64 * price);
        let mut usage = self.lock();
        usage.requests += 1;
        usage.unpriced_requests += u64::from(price.is_none());
        usage.tokens_reserved += tokens;
        usage.cost_reserved_usd += cost;
        Attempt {
            ledger: self,
            tokens,
            cost,
            model: model.to_string(),
            started: Instant::now(),
            settled: false,
        }
    }

    pub(crate) fn add_queue_ms(&self, ms: u64) {
        self.lock().queue_ms += ms;
    }

    pub(crate) fn add_retry(&self) {
        self.lock().transient_retries += 1;
    }

    pub(crate) fn add_backoff_ms(&self, ms: u64) {
        self.lock().backoff_ms += ms;
    }
}

/// One sent attempt. It ends exactly once: settled by reported usage, or
/// on drop as an attempt without usage. Either way its time counts in
/// `provider_ms`.
#[derive(Debug)]
pub(crate) struct Attempt<'a> {
    ledger: &'a UsageLedger,
    tokens: u64,
    cost: f64,
    model: String,
    started: Instant,
    settled: bool,
}

impl Attempt<'_> {
    /// Settle the reservation with the reported usage. Usage of zero is no
    /// report, and the attempt stays unverified.
    pub(crate) fn settle(&mut self, actual: &Usage) {
        let total = actual.total();
        if self.settled || total == 0 {
            return;
        }
        let mut usage = self.ledger.lock();
        usage.tokens_reserved -= self.tokens;
        usage.cost_reserved_usd = (usage.cost_reserved_usd - self.cost).max(0.0);
        usage.tokens_reported += total;
        usage.tokens_released += self.tokens.saturating_sub(total);
        usage.reservation_overrun_tokens += total.saturating_sub(self.tokens);
        if self.cost > 0.0 {
            *usage.cost_reported_estimate_usd.get_or_insert(0.0) += cost_usd(&self.model, actual);
        }
        self.settled = true;
    }
}

impl Drop for Attempt<'_> {
    fn drop(&mut self) {
        let elapsed = elapsed_ms(self.started);
        let mut usage = self.ledger.lock();
        if !self.settled {
            usage.tokens_reserved -= self.tokens;
            usage.tokens_unverified += self.tokens;
            usage.cost_reserved_usd = (usage.cost_reserved_usd - self.cost).max(0.0);
            usage.cost_unverified_usd += self.cost;
            usage.requests_without_usage += 1;
        }
        usage.provider_ms += elapsed;
    }
}

/// Milliseconds since `start`, saturated.
pub(crate) fn elapsed_ms(start: Instant) -> u64 {
    u64::try_from(start.elapsed().as_millis()).unwrap_or(u64::MAX)
}

/// The tokens reserved for one attempt: the serialized size of the
/// conversation and the tools as a byte proxy for input tokens, the system
/// prompt, a fixed overhead, and the output limit.
///
/// The conversation is measured in the legacy transcript encoding, where
/// each message carried an id, a timestamp and, for answers, the model,
/// usage and stop reason. Those values are not kept, so fixed-width
/// stand-ins of the usual length take their place.
#[must_use]
pub fn reservation_tokens(request: &ChatRequest) -> u64 {
    let conversation = json_len(&legacy::messages(&request.model, &request.messages));
    let tools = json_len(&legacy::tools(&request.tools));
    conversation
        .saturating_add(tools)
        .saturating_add(request.system.len() as u64)
        .saturating_add(RESERVATION_OVERHEAD_BYTES)
        .saturating_add(request.max_tokens)
}

fn json_len(value: &impl Serialize) -> u64 {
    serde_json::to_vec(value).map_or(0, |bytes| bytes.len() as u64)
}

/// The legacy transcript encoding, for its length only.
mod legacy {
    use super::{Block, Message, Serialize, ToolSchema, Usage, Value};

    /// A version 4 UUID has 36 characters.
    const ID: &str = "00000000-0000-4000-8000-000000000000";
    /// An RFC 3339 UTC time with microseconds, as the clock gave it.
    const TIMESTAMP: &str = "1970-01-01T00:00:00.000000+00:00";

    #[derive(Serialize)]
    #[serde(tag = "type")]
    pub(super) enum LegacyMessage<'a> {
        #[serde(rename = "user")]
        User {
            uuid: &'static str,
            timestamp: &'static str,
            content: Vec<LegacyBlock<'a>>,
            is_meta: bool,
            is_compact_summary: bool,
        },
        #[serde(rename = "assistant")]
        Assistant {
            uuid: &'static str,
            timestamp: &'static str,
            content: Vec<LegacyBlock<'a>>,
            model: &'a str,
            usage: LegacyUsage,
            stop_reason: &'static str,
        },
    }

    #[derive(Serialize)]
    #[serde(tag = "type")]
    pub(super) enum LegacyBlock<'a> {
        #[serde(rename = "text")]
        Text { text: &'a str },
        #[serde(rename = "tool_use")]
        ToolUse {
            id: &'a str,
            name: &'a str,
            input: &'a Value,
        },
        #[serde(rename = "tool_result")]
        ToolResult {
            tool_use_id: &'a str,
            content: &'a str,
            is_error: bool,
        },
    }

    // The field names are the legacy encoding.
    #[allow(clippy::struct_field_names)]
    #[derive(Serialize)]
    pub(super) struct LegacyUsage {
        input_tokens: u64,
        output_tokens: u64,
        cache_creation_input_tokens: u64,
        cache_read_input_tokens: u64,
    }

    #[derive(Serialize)]
    pub(super) struct LegacyTool<'a> {
        name: &'a str,
        description: &'a str,
        input_schema: &'a Value,
    }

    pub(super) fn messages<'a>(model: &'a str, messages: &'a [Message]) -> Vec<LegacyMessage<'a>> {
        messages
            .iter()
            .map(|message| match message {
                Message::User(blocks) => LegacyMessage::User {
                    uuid: ID,
                    timestamp: TIMESTAMP,
                    content: blocks.iter().map(block).collect(),
                    is_meta: false,
                    is_compact_summary: false,
                },
                Message::Assistant { content, usage } => LegacyMessage::Assistant {
                    uuid: ID,
                    timestamp: TIMESTAMP,
                    content: content.iter().map(block).collect(),
                    model,
                    usage: legacy_usage(usage),
                    stop_reason: if content
                        .iter()
                        .any(|block| matches!(block, Block::ToolUse { .. }))
                    {
                        "tool_use"
                    } else {
                        "end_turn"
                    },
                },
            })
            .collect()
    }

    pub(super) fn tools(tools: &[ToolSchema]) -> Vec<LegacyTool<'_>> {
        tools
            .iter()
            .map(|tool| LegacyTool {
                name: &tool.name,
                description: &tool.description,
                input_schema: &tool.input_schema,
            })
            .collect()
    }

    fn block(block: &Block) -> LegacyBlock<'_> {
        match block {
            Block::Text(text) => LegacyBlock::Text { text },
            Block::ToolUse { id, name, input } => LegacyBlock::ToolUse { id, name, input },
            Block::ToolResult {
                tool_use_id,
                content,
                is_error,
            } => LegacyBlock::ToolResult {
                tool_use_id,
                content,
                is_error: *is_error,
            },
        }
    }

    fn legacy_usage(usage: &Usage) -> LegacyUsage {
        LegacyUsage {
            input_tokens: usage.input_tokens,
            output_tokens: usage.output_tokens,
            cache_creation_input_tokens: usage.cache_write_tokens,
            cache_read_input_tokens: usage.cache_read_tokens,
        }
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::provider::ToolChoice;

    fn request(messages: Vec<Message>, tools: Vec<ToolSchema>) -> ChatRequest {
        ChatRequest {
            model: "m".into(),
            system: "sys".into(),
            messages,
            tools,
            tool_choice: ToolChoice::Auto,
            max_tokens: 100,
            reasoning_effort: None,
        }
    }

    #[test]
    fn an_empty_request_reserves_the_envelope_and_the_output_limit() {
        // `[]` for the conversation and for the tools.
        assert_eq!(
            reservation_tokens(&request(vec![], vec![])),
            2 + 2 + 3 + 512 + 100
        );
    }

    #[test]
    fn the_conversation_is_measured_in_the_legacy_encoding() {
        let user = Message::User(vec![Block::Text("hi".into())]);
        let expected = r#"[{"type":"user","uuid":"00000000-0000-4000-8000-000000000000","timestamp":"1970-01-01T00:00:00.000000+00:00","content":[{"type":"text","text":"hi"}],"is_meta":false,"is_compact_summary":false}]"#;
        let tools = vec![ToolSchema {
            name: "Read".into(),
            description: "d".into(),
            input_schema: json!({"type": "object"}),
        }];
        let tools_json = r#"[{"name":"Read","description":"d","input_schema":{"type":"object"}}]"#;
        assert_eq!(
            reservation_tokens(&request(vec![user], tools)),
            (expected.len() + tools_json.len() + 3 + 512 + 100) as u64
        );
    }

    #[test]
    fn an_answer_carries_its_model_usage_and_stop_reason() {
        let answer = Message::Assistant {
            content: vec![Block::ToolUse {
                id: "c".into(),
                name: "Read".into(),
                input: json!({}),
            }],
            usage: Usage {
                input_tokens: 12,
                ..Usage::default()
            },
        };
        let expected = r#"[{"type":"assistant","uuid":"00000000-0000-4000-8000-000000000000","timestamp":"1970-01-01T00:00:00.000000+00:00","content":[{"type":"tool_use","id":"c","name":"Read","input":{}}],"model":"m","usage":{"input_tokens":12,"output_tokens":0,"cache_creation_input_tokens":0,"cache_read_input_tokens":0},"stop_reason":"tool_use"}]"#;
        assert_eq!(
            json_len(&legacy::messages("m", std::slice::from_ref(&answer))),
            expected.len() as u64
        );
    }

    #[test]
    fn the_estimate_needs_usage_and_a_price_for_every_attempt() {
        let mut usage = BudgetUsage {
            cost_reported_estimate_usd: Some(0.5),
            ..BudgetUsage::default()
        };
        assert_eq!(usage.estimated_cost_usd(), Some(0.5));
        usage.unpriced_requests = 1;
        assert_eq!(usage.estimated_cost_usd(), None);
        usage.unpriced_requests = 0;
        usage.requests_without_usage = 1;
        assert_eq!(usage.estimated_cost_usd(), None);
    }
}
