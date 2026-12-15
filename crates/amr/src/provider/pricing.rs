//! The legacy built-in price table. It fills the `cost_usd` fields of
//! records and the reported cost estimate of `budget.json`; it is not a
//! source of truth for what a run costs.

use super::Usage;

/// The base URL of the standard API at `api.openai.com`.
pub const STANDARD_OPENAI_BASE_URL: &str = "https://api.openai.com/v1";

/// The one model with a reservation price, and only on the standard API.
const RESERVATION_PRICED_MODEL: &str = "gpt-6-luna";

/// Dollars per reserved token of [`RESERVATION_PRICED_MODEL`].
const RESERVATION_PRICE_PER_TOKEN: f64 = 0.50 / 1_000_000.0;

/// Dollars per million tokens.
#[derive(Debug, Clone, Copy, PartialEq)]
struct ModelPrices {
    input: f64,
    output: f64,
    cache_read: f64,
    cache_write: f64,
}

impl ModelPrices {
    const fn new(input: f64, output: f64, cache_read: f64, cache_write: f64) -> Self {
        Self {
            input,
            output,
            cache_read,
            cache_write,
        }
    }
}

/// Legacy dollar cost of `usage` for `model`. Unknown models cost nothing.
#[must_use]
pub fn cost_usd(model: &str, usage: &Usage) -> f64 {
    let prices = prices_for_model(model);
    usage.input_tokens as f64 * prices.input / 1_000_000.0
        + usage.output_tokens as f64 * prices.output / 1_000_000.0
        + usage.cache_read_tokens as f64 * prices.cache_read / 1_000_000.0
        + usage.cache_write_tokens as f64 * prices.cache_write / 1_000_000.0
}

/// Whether `base_url` is [`STANDARD_OPENAI_BASE_URL`].
#[must_use]
pub fn is_standard_openai(base_url: &str) -> bool {
    base_url.trim_end_matches('/') == STANDARD_OPENAI_BASE_URL
}

/// Dollars per reserved token of `model`, or `None` when the model has no
/// reservation price. Only GPT-6 Luna on the standard API has one;
/// every other request counts as unpriced.
#[must_use]
pub fn reservation_price(standard_openai: bool, model: &str) -> Option<f64> {
    (standard_openai && model == RESERVATION_PRICED_MODEL).then_some(RESERVATION_PRICE_PER_TOKEN)
}

/// The table is matched by substring in this order, so more specific names
/// come first.
fn prices_for_model(model: &str) -> ModelPrices {
    let lower = model.to_lowercase();
    let has = |part: &str| lower.contains(part);
    if has("opus") {
        ModelPrices::new(15.0, 75.0, 1.5, 18.75)
    } else if has("sonnet") {
        ModelPrices::new(3.0, 15.0, 0.3, 3.75)
    } else if has("haiku") {
        ModelPrices::new(0.25, 1.25, 0.03, 0.3)
    } else if lower == RESERVATION_PRICED_MODEL {
        ModelPrices::new(0.10, 0.50, 0.01, 0.125)
    } else if has("gpt-5.4") && !has("mini") && !has("nano") {
        ModelPrices::new(2.50, 10.0, 1.25, 2.50)
    } else if has("gpt-5.4-mini") {
        ModelPrices::new(0.40, 1.60, 0.20, 0.40)
    } else if has("gpt-5.4-nano") {
        ModelPrices::new(0.10, 0.40, 0.05, 0.10)
    } else if has("gpt-4.1") && !has("mini") && !has("nano") {
        ModelPrices::new(2.0, 8.0, 0.50, 2.0)
    } else if has("gpt-4.1-mini") {
        ModelPrices::new(0.40, 1.60, 0.10, 0.40)
    } else if has("gpt-4.1-nano") {
        ModelPrices::new(0.10, 0.40, 0.025, 0.10)
    } else if lower.starts_with("o3") || lower.starts_with("o1") {
        ModelPrices::new(10.0, 40.0, 2.50, 10.0)
    } else if has("gpt-4o") {
        ModelPrices::new(2.50, 10.0, 1.25, 2.50)
    } else if has("grok") {
        ModelPrices::new(3.0, 15.0, 0.0, 0.0)
    } else if has("gemini") && has("pro") {
        ModelPrices::new(1.25, 5.0, 0.0, 0.0)
    } else if has("gemini") && has("flash") {
        ModelPrices::new(0.15, 0.60, 0.0, 0.0)
    } else if has("deepseek") {
        ModelPrices::new(0.27, 1.10, 0.07, 0.27)
    } else if has("mistral") && has("large") {
        ModelPrices::new(2.0, 6.0, 0.0, 0.0)
    } else {
        ModelPrices::new(0.0, 0.0, 0.0, 0.0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn usage(input: u64, output: u64, cache_read: u64, cache_write: u64) -> Usage {
        Usage {
            input_tokens: input,
            output_tokens: output,
            cache_read_tokens: cache_read,
            cache_write_tokens: cache_write,
        }
    }

    #[test]
    fn deepseek_prices_every_token_kind() {
        let cost = cost_usd(
            "deepseek-v4.1-flash",
            &usage(1_000_000, 1_000_000, 1_000_000, 1_000_000),
        );
        assert!((cost - (0.27 + 1.10 + 0.07 + 0.27)).abs() < 1e-12);
    }

    #[test]
    fn cost_sums_the_products_in_the_legacy_order() {
        let tokens = usage(1234, 567, 89, 0);
        let expected: f64 = 1234.0 * 0.27 / 1_000_000.0
            + 567.0 * 1.10 / 1_000_000.0
            + 89.0 * 0.07 / 1_000_000.0
            + 0.0 * 0.27 / 1_000_000.0;
        assert_eq!(
            cost_usd("DeepSeek-Chat", &tokens).to_bits(),
            expected.to_bits()
        );
    }

    #[test]
    fn an_unknown_model_is_free() {
        assert!(
            cost_usd("local-llama", &usage(1_000_000, 1_000_000, 0, 0)).abs() < f64::MIN_POSITIVE
        );
    }

    #[test]
    fn specific_names_match_before_general_ones() {
        let one_million_input = usage(1_000_000, 0, 0, 0);
        assert!((cost_usd("gpt-4.1-mini", &one_million_input) - 0.40).abs() < 1e-12);
        assert!((cost_usd("gpt-6-luna", &one_million_input) - 0.10).abs() < 1e-12);
        assert!((cost_usd("claude-opus-4", &one_million_input) - 15.0).abs() < 1e-12);
    }

    #[test]
    fn only_luna_on_the_standard_api_has_a_reservation_price() {
        assert!(is_standard_openai("https://api.openai.com/v1/"));
        assert!(reservation_price(true, "gpt-6-luna").is_some());
        assert!(reservation_price(false, "gpt-6-luna").is_none());
        assert!(reservation_price(true, "deepseek-v4.1-flash").is_none());
    }
}
