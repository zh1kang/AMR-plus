//! `FileRead`: a bounded page of numbered source lines.

use std::fmt::Write as _;
use std::io::{BufRead, BufReader};

use serde_json::{Value, json};

use super::{ReadScope, Tool};
use crate::error::ToolError;

/// Page budget in bytes, footer included.
const PAGE_BYTES: usize = 12_000;
/// Room kept for the footer.
const FOOTER_BYTES: usize = 32;

/// Reads a page of numbered UTF-8 lines with an explicit continuation.
pub struct FileRead;

#[async_trait::async_trait]
impl Tool for FileRead {
    fn name(&self) -> &'static str {
        "FileRead"
    }

    fn description(&self) -> &'static str {
        "Read a bounded page of numbered UTF-8 source lines. Use the continuation when returned."
    }

    fn input_schema(&self) -> Value {
        json!({"type": "object", "required": ["file_path"], "properties": {
            "file_path": {"type": "string"},
            "offset": {"type": "integer", "minimum": 1, "description": "First line, one-based"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Maximum lines"},
            "column_bytes": {"type": "integer", "minimum": 0, "description": "Continuation byte offset within the first line"}
        }})
    }

    async fn call(&self, input: &Value, scope: &ReadScope) -> Result<String, ToolError> {
        let requested = input
            .get("file_path")
            .and_then(Value::as_str)
            .ok_or_else(|| ToolError::InvalidInput("file_path required".into()))?;
        let start = input["offset"].as_u64().unwrap_or(1).max(1);
        let limit = input["limit"].as_u64().unwrap_or(80).clamp(1, 200);
        let column =
            usize::try_from(input["column_bytes"].as_u64().unwrap_or(0)).unwrap_or(usize::MAX);
        let path = scope.resolve(requested)?;
        let Some(path) = path
            .canonical()
            .filter(|path| std::fs::metadata(path).is_ok_and(|metadata| metadata.is_file()))
        else {
            return Err(ToolError::InvalidInput(
                "FileRead requires a regular source file".into(),
            ));
        };
        let file = std::fs::File::open(path)
            .map_err(|error| ToolError::ExecutionFailed(error.to_string()))?;
        page(BufReader::new(file), start, limit, column)
    }
}

/// Lines `start..start + limit` of `reader` as `{n}\t{line}`, the first line
/// from byte `column`, within [`PAGE_BYTES`].
fn page(
    mut reader: impl BufRead,
    start: u64,
    limit: u64,
    column: usize,
) -> Result<String, ToolError> {
    let mut text = String::new();
    let mut out = String::new();
    let mut number: u64 = 1;
    loop {
        text.clear();
        if reader
            .read_line(&mut text)
            .map_err(|error| ToolError::ExecutionFailed(error.to_string()))?
            == 0
        {
            break;
        }
        if number >= start {
            if number - start == limit {
                let _ = write!(out, "\nPage ends. Continue at offset {number}.");
                break;
            }
            let skip = if number == start { column } else { 0 };
            let tail = text
                .get(skip..)
                .ok_or_else(|| ToolError::InvalidInput("invalid byte continuation".into()))?;
            let room = PAGE_BYTES.saturating_sub(out.len() + FOOTER_BYTES);
            if tail.len() > room {
                let mut end = room;
                while !tail.is_char_boundary(end) {
                    end -= 1;
                }
                if end > 0 {
                    let _ = writeln!(out, "{number}\t{}", &tail[..end]);
                }
                let _ = write!(
                    out,
                    "\nPage truncated. Continue at offset {number}, column_bytes {}.",
                    skip + end
                );
                break;
            }
            let _ = write!(out, "{number}\t{tail}");
        }
        number += 1;
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn read(text: &str, start: u64, limit: u64, column: usize) -> Result<String, ToolError> {
        page(text.as_bytes(), start, limit, column)
    }

    #[test]
    fn page_should_number_lines_and_point_at_the_next_line() {
        assert_eq!(
            read("a\nb\nc\n", 1, 2, 0).unwrap(),
            "1\ta\n2\tb\n\nPage ends. Continue at offset 3."
        );
    }

    #[test]
    fn page_should_end_without_footer_at_end_of_file() {
        assert_eq!(read("a\nb", 2, 5, 0).unwrap(), "2\tb");
        assert_eq!(read("a\n", 5, 5, 0).unwrap(), "");
    }

    #[test]
    fn page_should_truncate_a_long_line_on_a_char_boundary() {
        let line = format!("a{}", "é".repeat(7_000));
        let out = read(&line, 1, 1, 0).unwrap();
        let (_, footer) = out.split_once("\n\n").unwrap();
        assert_eq!(
            footer,
            "Page truncated. Continue at offset 1, column_bytes 11967."
        );
        let rest = read(&line, 1, 1, 11_967).unwrap();
        assert!(rest.starts_with("1\té"));
    }

    #[test]
    fn page_should_reject_a_column_inside_a_char_or_past_the_line() {
        for column in [1, 99] {
            let error = read("é\n", 1, 1, column).unwrap_err();
            assert_eq!(
                error.to_string(),
                "Invalid input: invalid byte continuation"
            );
        }
    }

    #[test]
    fn page_should_fail_on_invalid_utf8() {
        let error = page(&b"ok\n\xff\n"[..], 1, 5, 0).unwrap_err();
        assert_eq!(
            error.to_string(),
            "Tool execution failed: stream did not contain valid UTF-8"
        );
    }
}
