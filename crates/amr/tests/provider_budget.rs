//! The `budget.json` record bytes.
#![allow(clippy::unwrap_used, clippy::expect_used)]

use std::path::Path;

use amr::artifact::pretty_json;
use amr::error::ProviderError;
use amr::provider::governed::{EventStream, Governed, RunSettings, Upstream};
use amr::provider::ledger::{BudgetLimits, BudgetRecord, BudgetUsage};
use amr::provider::{ChatFailure, ChatProvider, ChatRequest};

const ATTEMPTS: &str = "tests/fixtures/heldout/amr/runs/mapreduce/realvuln-dvna-1";

/// The record of a scan with no request, in the legacy bytes.
const EMPTY_RECORD: &str = r#"{
  "limits": {
    "dollars": null,
    "max_in_flight": 16,
    "output_per_request": 65536,
    "requests": 0,
    "seconds": 0,
    "tokens": 0
  },
  "usage": {
    "backoff_ms": 0,
    "cost_reported_estimate_usd": null,
    "cost_reserved_usd": 0.0,
    "cost_unverified_usd": 0.0,
    "denied_requests": 0,
    "provider_ms": 0,
    "queue_ms": 0,
    "requests": 0,
    "requests_without_usage": 0,
    "reservation_overrun_tokens": 0,
    "tokens_released": 0,
    "tokens_reported": 0,
    "tokens_reserved": 0,
    "tokens_unverified": 0,
    "transient_retries": 0,
    "unpriced_requests": 0
  }
}"#;

/// An upstream that refuses every request.
struct Refusing;

#[async_trait::async_trait]
impl Upstream for Refusing {
    async fn open(&self, _: &ChatRequest) -> Result<EventStream, ProviderError> {
        Err(ProviderError::Auth("refused".into()))
    }
}

fn settings() -> RunSettings {
    RunSettings {
        output_per_request: 65_536,
        max_in_flight: 16,
        allowed_models: vec!["deepseek-v4.1-flash".into()],
        standard_openai: false,
    }
}

#[test]
fn a_scan_without_requests_writes_the_legacy_bytes() {
    let provider = Governed::new(Refusing, settings());
    let bytes = pretty_json(&provider.budget_record()).unwrap();
    assert_eq!(String::from_utf8(bytes).unwrap(), EMPTY_RECORD);
}

#[test]
fn completion_limits_have_no_caps() {
    assert_eq!(
        BudgetLimits::completion(65_536, 16),
        BudgetLimits {
            dollars: None,
            max_in_flight: 16,
            output_per_request: 65_536,
            requests: 0,
            seconds: 0,
            tokens: 0,
        }
    );
}

#[test]
fn saved_records_round_trip_byte_for_byte() {
    for attempt in ["attempt-0", "attempt-1"] {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join(ATTEMPTS)
            .join(attempt)
            .join("budget.json");
        let saved = std::fs::read(&path).unwrap();
        let record: BudgetRecord = serde_json::from_slice(&saved).unwrap();
        assert_eq!(pretty_json(&record).unwrap(), saved, "{}", path.display());
    }
}

#[test]
fn non_zero_costs_keep_their_float_form() {
    let record = BudgetRecord {
        limits: BudgetLimits::completion(512, 1),
        usage: BudgetUsage {
            cost_reported_estimate_usd: Some(0.000_123),
            cost_unverified_usd: 1.5,
            ..BudgetUsage::default()
        },
    };
    let text = String::from_utf8(pretty_json(&record).unwrap()).unwrap();
    assert!(text.contains("\"cost_reported_estimate_usd\": 0.000123,"));
    assert!(text.contains("\"cost_unverified_usd\": 1.5,"));
}

#[tokio::test]
async fn a_refused_request_is_one_attempt_without_usage() {
    let provider = Governed::new(Refusing, settings());
    let request = ChatRequest {
        model: "deepseek-v4.1-flash".into(),
        system: String::new(),
        messages: Vec::new(),
        tools: Vec::new(),
        tool_choice: amr::provider::ToolChoice::Auto,
        max_tokens: 1,
        reasoning_effort: None,
    };
    assert!(matches!(
        provider.complete(&request).await,
        Err(ChatFailure::Request(ProviderError::Auth(_)))
    ));
    let usage = provider.budget_record().usage;
    assert_eq!(usage.requests, 1);
    assert_eq!(usage.requests_without_usage, 1);
    // `[]` twice, the overhead and the run's output limit.
    assert_eq!(usage.tokens_unverified, 2 + 2 + 512 + 65_536);
    assert_eq!(usage.tokens_reserved, 0);
}
