//! Extraction of the JSON value a worker embedded in its answer text.
//!
//! Model answers are free text. The value is taken from the first fenced
//! block, else from the first balanced `{…}` or `[…]` span, else from the
//! whole text.

use serde_json::Value;

/// The most likely JSON value in `text`.
#[must_use]
pub fn extract_json_value(text: &str) -> Option<Value> {
    if let Some(block) = fenced_block(text)
        && let Ok(value) = serde_json::from_str::<Value>(block.trim())
    {
        return Some(value);
    }
    if let Some(span) = balanced_span(text)
        && let Ok(value) = serde_json::from_str::<Value>(span)
    {
        return Some(value);
    }
    serde_json::from_str::<Value>(text.trim()).ok()
}

/// The body of the first fenced block, after an optional language tag line.
fn fenced_block(text: &str) -> Option<&str> {
    let start = text.find("```")?;
    let after = &text[start + 3..];
    let body_start = after.find('\n').map_or(0, |index| index + 1);
    let body = &after[body_start..];
    let end = body.find("```")?;
    Some(&body[..end])
}

/// The first balanced span that opens with `{` or `[`, ignoring brackets in
/// strings.
fn balanced_span(text: &str) -> Option<&str> {
    let bytes = text.as_bytes();
    let start = bytes
        .iter()
        .position(|&byte| byte == b'{' || byte == b'[')?;
    let open = bytes[start];
    let close = if open == b'{' { b'}' } else { b']' };
    let mut depth = 0i64;
    let mut in_string = false;
    let mut escaped = false;
    for (index, &byte) in bytes.iter().enumerate().skip(start) {
        if in_string {
            if escaped {
                escaped = false;
            } else if byte == b'\\' {
                escaped = true;
            } else if byte == b'"' {
                in_string = false;
            }
            continue;
        }
        if byte == b'"' {
            in_string = true;
        } else if byte == open {
            depth += 1;
        } else if byte == close {
            depth -= 1;
            if depth == 0 {
                return Some(&text[start..=index]);
            }
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn extract_should_prefer_the_fenced_block() {
        let text = "note {\"a\":0}\n```json\n{\"a\": 1}\n```";
        assert_eq!(extract_json_value(text), Some(serde_json::json!({"a": 1})));
    }

    #[test]
    fn extract_should_fall_back_to_the_first_balanced_span() {
        let text = "Result: {\"a\": \"}\"} trailing";
        assert_eq!(
            extract_json_value(text),
            Some(serde_json::json!({"a": "}"}))
        );
    }

    #[test]
    fn extract_should_return_none_for_prose() {
        assert_eq!(extract_json_value("no json here"), None);
    }
}
