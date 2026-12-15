//! Findings: the record a worker reports, how an answer is judged, and the
//! deterministic orderings and deduplications applied to the set.

pub mod judge;
pub mod order;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::answer::extract_json_value;

/// Triage severity. `P0` is the most severe.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum Severity {
    /// Critical.
    P0,
    /// High.
    P1,
    /// Other supported findings.
    P2,
}

impl Severity {
    /// Higher is more severe.
    #[must_use]
    pub fn rank(self) -> u8 {
        match self {
            Self::P0 => 3,
            Self::P1 => 2,
            Self::P2 => 1,
        }
    }
}

impl std::str::FromStr for Severity {
    type Err = String;

    fn from_str(text: &str) -> Result<Self, Self::Err> {
        match text.trim().to_ascii_uppercase().as_str() {
            "P0" => Ok(Self::P0),
            "P1" => Ok(Self::P1),
            "P2" => Ok(Self::P2),
            other => Err(format!(
                "invalid severity `{other}` (expected P0, P1, or P2)"
            )),
        }
    }
}

/// One reported issue. Field order is the artifact order.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Finding {
    /// Identifier within a run; backfilled when a worker leaves it empty.
    #[serde(default)]
    pub id: String,
    /// CWE identifier, such as `CWE-89`.
    #[serde(default)]
    pub cwe: Option<String>,
    /// Repository-relative path with `/` separators once judged.
    pub file: String,
    /// One-based inclusive `[start, end]`.
    #[serde(default)]
    pub line_range: Option<(usize, usize)>,
    /// Severity.
    pub severity: Severity,
    /// Confidence in `[0, 1]`; the words low, medium and high are accepted.
    #[serde(default, deserialize_with = "confidence_from_number_or_word")]
    pub confidence: f64,
    /// Short title.
    pub title: String,
    /// Why the issue is real.
    #[serde(default)]
    pub root_cause: String,
    /// Cleared on judged findings; the prompts ask for it to stay blank.
    #[serde(default)]
    pub exploit_preconditions: String,
    /// Quoted code or data flow.
    #[serde(default)]
    pub evidence: String,
    /// The selector of the originating signal, when known.
    #[serde(default)]
    pub selector_id: Option<String>,
    /// The worker assignment the finding came from.
    #[serde(default)]
    pub shard_id: Option<String>,
}

/// A confidence written as a word would otherwise fail the finding, and one
/// failed finding discards the whole answer.
fn confidence_from_number_or_word<'de, D>(deserializer: D) -> Result<f64, D::Error>
where
    D: serde::Deserializer<'de>,
{
    #[derive(Deserialize)]
    #[serde(untagged)]
    enum Confidence {
        Number(f64),
        Word(String),
    }
    match Confidence::deserialize(deserializer)? {
        Confidence::Number(number) => Ok(number),
        Confidence::Word(word) => match word.trim().to_ascii_lowercase().as_str() {
            "low" => Ok(0.3),
            "medium" | "moderate" => Ok(0.6),
            "high" => Ok(0.9),
            other => other
                .parse::<f64>()
                .ok()
                .filter(|number| number.is_finite())
                .ok_or_else(|| {
                    serde::de::Error::custom(format!(
                        "confidence is neither a number nor low, medium or high: {word}"
                    ))
                }),
        },
    }
}

/// The findings of a worker answer: a top-level array or a `findings` array.
/// `None` when there is no such array or any element does not parse, because
/// a partly parsed answer would hide findings.
#[must_use]
pub fn parse_findings(text: &str) -> Option<Vec<Finding>> {
    let value = extract_json_value(text)?;
    findings_array(&value)?
        .iter()
        .map(|item| serde_json::from_value::<Finding>(item.clone()).ok())
        .collect()
}

fn findings_array(value: &Value) -> Option<&Vec<Value>> {
    if value.is_array() {
        value.as_array()
    } else {
        value.get("findings").and_then(Value::as_array)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn confidence_should_accept_words_and_numeric_strings() {
        let parse = |confidence: &str| {
            let text = format!(
                r#"[{{"file":"a","severity":"P1","title":"t","confidence":{confidence}}}]"#
            );
            parse_findings(&text).map(|found| found[0].confidence)
        };
        assert_eq!(parse("\"High\""), Some(0.9));
        assert_eq!(parse("\"moderate\""), Some(0.6));
        assert_eq!(parse("\"0.25\""), Some(0.25));
        assert_eq!(parse("0.5"), Some(0.5));
        assert_eq!(parse("\"sure\""), None);
    }

    #[test]
    fn parse_findings_should_reject_an_answer_with_one_bad_element() {
        let text = r#"{"findings":[{"file":"a","severity":"P1","title":"t"},{"file":"b"}]}"#;
        assert_eq!(parse_findings(text), None);
    }

    #[test]
    fn parse_findings_should_reject_an_envelope_without_findings() {
        assert_eq!(parse_findings(r#"{"error":"x"}"#), None);
        assert_eq!(parse_findings(r#"{"findings":[]}"#), Some(Vec::new()));
    }
}
