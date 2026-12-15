//! The governed provider: the single owner of retries, request timeouts,
//! the allowed models, the output limit, concurrency and usage accounting.
//! There is no second retry layer and no fallback model.

use std::pin::Pin;
use std::time::{Duration, Instant};

use futures::{Stream, StreamExt};
use tokio::sync::Semaphore;

use super::ledger::{
    Attempt, BudgetLimits, BudgetRecord, BudgetUsage, UsageLedger, elapsed_ms, reservation_tokens,
};
use super::pricing::reservation_price;
use super::{ChatFailure, ChatProvider, ChatRequest, Completion};
use crate::error::ProviderError;

/// The error of an attempt whose response did not start in time.
pub const REQUEST_DID_NOT_START: &str = "request did not start";
/// The error of a stream that outlived the backstop.
pub const REQUEST_STREAM_TIMED_OUT: &str = "request stream timed out";
/// The error of an event stream that ended without a terminal event.
const STREAM_ENDED_EARLY: &str = "provider stream interrupted before terminal event";

/// One event of a response stream.
#[derive(Debug, Clone, PartialEq)]
pub enum StreamEvent {
    /// Answer text.
    Text(String),
    /// A tool call finished while the stream goes on. Like text, it is
    /// output: after it, a broken stream is no longer retried.
    ToolCall,
    /// The response is complete.
    Done(Completion),
    /// The stream broke.
    Error(String),
}

/// The events of one attempt, ending with `Done` or `Error`.
pub type EventStream = Pin<Box<dyn Stream<Item = StreamEvent> + Send>>;

/// One attempt at a model, without retries.
#[async_trait::async_trait]
pub trait Upstream: Send + Sync {
    /// Send `request` and return its events once the response has started.
    async fn open(&self, request: &ChatRequest) -> Result<EventStream, ProviderError>;
}

/// When and how often a failed attempt is repeated, and how long an
/// attempt may take.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RetryPolicy {
    /// Retries of one request, shared by opening and streaming.
    pub max_retries: u32,
    /// The first delay; each retry doubles it.
    pub base_delay_ms: u64,
    /// The longest delay, unless the provider asks for longer.
    pub max_delay_ms: u64,
    /// Whether to add a clock-based delay below one second.
    pub jitter: bool,
    /// Longest wait for a response to start.
    pub start_timeout: Duration,
    /// Longest a response may stream. It is not an idle limit, because
    /// reasoning output reaches the connection but not the event stream.
    pub stream_backstop: Duration,
}

impl Default for RetryPolicy {
    /// Eight retries with delays of 2, 4, 8, 16, 32, 60, 60 and 60 seconds,
    /// so a provider outage of about four minutes does not fail a request.
    fn default() -> Self {
        Self {
            max_retries: 8,
            base_delay_ms: 2_000,
            max_delay_ms: 60_000,
            jitter: true,
            start_timeout: Duration::from_mins(3),
            stream_backstop: Duration::from_mins(30),
        }
    }
}

impl RetryPolicy {
    /// The delay before retry number `retry` (from 0): doubling from the
    /// base up to the cap, at least `retry_after_ms`, plus jitter.
    #[must_use]
    pub fn delay_ms(&self, retry: u32, retry_after_ms: u64) -> u64 {
        let jitter = if self.jitter {
            u64::from(
                std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .unwrap_or_default()
                    .subsec_nanos(),
            ) % 1000
        } else {
            0
        };
        self.base_delay_ms
            .checked_shl(retry)
            .map_or(self.max_delay_ms, |delay| delay.min(self.max_delay_ms))
            .max(retry_after_ms)
            .saturating_add(jitter)
    }
}

/// Whether a stream error before any output is worth another attempt. A
/// timeout, a too-long prompt, an output limit or a content filter would
/// fail again.
fn is_retryable_stream_error(reason: &str) -> bool {
    let lower = reason.to_ascii_lowercase();
    reason != REQUEST_STREAM_TIMED_OUT
        && !lower.contains("prompt is too long")
        && !lower.contains("max_tokens")
        && !lower.contains("content filter")
        && !lower.contains("content_filter")
}

/// The run settings of a [`Governed`] provider.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RunSettings {
    /// The output token limit that replaces the limit of every request.
    pub output_per_request: u64,
    /// Requests open at once; at least 1.
    pub max_in_flight: usize,
    /// The models a request may name.
    pub allowed_models: Vec<String>,
    /// Whether the endpoint is the standard API at `api.openai.com`, which decides the
    /// reservation price (see [`reservation_price`]).
    pub standard_openai: bool,
}

/// A provider with the run's retry policy, limits and usage ledger.
pub struct Governed<P> {
    inner: P,
    policy: RetryPolicy,
    slots: Semaphore,
    limits: BudgetLimits,
    allowed_models: Vec<String>,
    standard_openai: bool,
    ledger: UsageLedger,
}

impl<P> std::fmt::Debug for Governed<P> {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Governed")
            .field("policy", &self.policy)
            .field("limits", &self.limits)
            .field("allowed_models", &self.allowed_models)
            .finish_non_exhaustive()
    }
}

impl<P: Upstream> Governed<P> {
    /// Govern `inner` with the default retry policy.
    #[must_use]
    pub fn new(inner: P, settings: RunSettings) -> Self {
        Self {
            inner,
            policy: RetryPolicy::default(),
            slots: Semaphore::new(settings.max_in_flight.max(1)),
            limits: BudgetLimits::completion(settings.output_per_request, settings.max_in_flight),
            allowed_models: settings.allowed_models,
            standard_openai: settings.standard_openai,
            ledger: UsageLedger::default(),
        }
    }

    /// Replace the retry policy.
    #[must_use]
    pub fn with_policy(mut self, policy: RetryPolicy) -> Self {
        self.policy = policy;
        self
    }

    /// The run's limits as `budget.json` states them.
    #[must_use]
    pub fn limits(&self) -> BudgetLimits {
        self.limits
    }

    /// A copy of the usage so far.
    #[must_use]
    pub fn usage(&self) -> BudgetUsage {
        self.ledger.snapshot()
    }

    /// The `budget.json` record of the usage so far.
    #[must_use]
    pub fn budget_record(&self) -> BudgetRecord {
        BudgetRecord {
            limits: self.limits,
            usage: self.usage(),
        }
    }

    /// Open an attempt, repeating transient failures.
    async fn open_with_retry(
        &self,
        request: &ChatRequest,
        tokens: u64,
        price: Option<f64>,
        retry: &mut u32,
    ) -> Result<(EventStream, Attempt<'_>), ProviderError> {
        loop {
            if !self.allowed_models.contains(&request.model) {
                self.ledger.deny();
                return Err(ProviderError::ModelNotAllowed(request.model.clone()));
            }
            let attempt = self.ledger.reserve(&request.model, tokens, price);
            let opened = tokio::time::timeout(self.policy.start_timeout, self.inner.open(request))
                .await
                .unwrap_or_else(|_| Err(ProviderError::Network(REQUEST_DID_NOT_START.into())));
            let error = match opened {
                Ok(events) => return Ok((events, attempt)),
                Err(error) => error,
            };
            drop(attempt);
            let retry_after_ms = match &error {
                ProviderError::RateLimited { retry_after_ms } => *retry_after_ms,
                ProviderError::Network(_) | ProviderError::Overloaded => 0,
                _ => return Err(error),
            };
            if *retry >= self.policy.max_retries {
                return Err(ProviderError::RetriesExhausted(Box::new(error)));
            }
            self.back_off(retry, retry_after_ms).await;
        }
    }

    /// Wait before the next retry and count it.
    async fn back_off(&self, retry: &mut u32, retry_after_ms: u64) {
        let delay = self.policy.delay_ms(*retry, retry_after_ms);
        *retry += 1;
        self.ledger.add_retry();
        let waiting = Instant::now();
        tokio::time::sleep(Duration::from_millis(delay)).await;
        self.ledger.add_backoff_ms(elapsed_ms(waiting));
    }
}

#[async_trait::async_trait]
impl<P: Upstream> ChatProvider for Governed<P> {
    async fn complete(&self, request: &ChatRequest) -> Result<Completion, ChatFailure> {
        let mut request = request.clone();
        // The run's limit is the limit: a caller's own default would
        // otherwise hold a larger run limit down.
        request.max_tokens = self.limits.output_per_request;
        let tokens = reservation_tokens(&request);
        let price = reservation_price(self.standard_openai, &request.model);

        let waiting = Instant::now();
        let _slot = self.slots.acquire().await.map_err(|_| {
            ChatFailure::Request(ProviderError::Stream("request queue is closed".into()))
        })?;
        self.ledger.add_queue_ms(elapsed_ms(waiting));

        let mut retry = 0;
        loop {
            let (mut events, mut attempt) = self
                .open_with_retry(&request, tokens, price, &mut retry)
                .await
                .map_err(ChatFailure::Request)?;
            let backstop = tokio::time::sleep(self.policy.stream_backstop);
            tokio::pin!(backstop);
            let mut forwarded = false;
            let mut text = String::new();
            let reason = loop {
                let event = tokio::select! {
                    () = &mut backstop => StreamEvent::Error(REQUEST_STREAM_TIMED_OUT.into()),
                    event = events.next() => {
                        event.unwrap_or_else(|| StreamEvent::Error(STREAM_ENDED_EARLY.into()))
                    }
                };
                match event {
                    StreamEvent::Text(delta) => {
                        forwarded = true;
                        text.push_str(&delta);
                    }
                    StreamEvent::ToolCall => forwarded = true,
                    StreamEvent::Done(completion) => {
                        attempt.settle(&completion.usage);
                        return Ok(completion);
                    }
                    StreamEvent::Error(reason) => break reason,
                }
            };
            drop(events);
            drop(attempt);
            if !forwarded && retry < self.policy.max_retries && is_retryable_stream_error(&reason) {
                self.back_off(&mut retry, 0).await;
                continue;
            }
            return Err(if forwarded {
                ChatFailure::Stream {
                    message: reason,
                    text,
                }
            } else {
                ChatFailure::Request(ProviderError::Stream(reason))
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retry_delay_grows_then_stays_at_the_cap() {
        let policy = RetryPolicy {
            jitter: false,
            ..RetryPolicy::default()
        };
        let delays: Vec<u64> = (0..policy.max_retries)
            .map(|retry| policy.delay_ms(retry, 0) / 1_000)
            .collect();
        assert_eq!(delays, [2, 4, 8, 16, 32, 60, 60, 60]);
        assert_eq!(policy.delay_ms(0, 90_000), 90_000);
    }

    #[test]
    fn jitter_stays_below_one_second() {
        let policy = RetryPolicy::default();
        let delay = policy.delay_ms(0, 0);
        assert!((2_000..3_000).contains(&delay));
    }

    #[test]
    fn only_transient_stream_errors_are_retried() {
        assert!(is_retryable_stream_error(
            "Chat Completions stream interrupted before a finish reason"
        ));
        assert!(!is_retryable_stream_error(REQUEST_STREAM_TIMED_OUT));
        assert!(!is_retryable_stream_error("Prompt is too long"));
        assert!(!is_retryable_stream_error("max_tokens exceeded"));
        assert!(!is_retryable_stream_error(
            "Chat Completions stream interrupted with finish reason: content_filter"
        ));
        assert!(!is_retryable_stream_error("blocked by content filter"));
    }
}
