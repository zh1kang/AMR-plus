//! `Grep`: content search with the external `rg`, or `grep -r` without it.

use std::collections::HashSet;
use std::ffi::OsString;
use std::fmt::Write as _;
use std::path::{Path, PathBuf};
use std::process::Stdio;

use serde_json::{Value, json};
use tokio::process::Command;

use super::{ReadScope, Tool};
use crate::error::ToolError;

/// Lines or entries shown when the call sets no `head_limit`.
const DEFAULT_HEAD_LIMIT: usize = 250;

/// Most bytes of matched text in one result. Long lines or `head_limit: 0`
/// could otherwise fill the worker's context with one call.
const MAX_RESULT_BYTES: usize = 256 * 1024;

/// Searches file contents under the read scope.
pub struct Grep {
    rg: Option<PathBuf>,
}

/// The `rg` binary a run searches with, recorded for provenance.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Ripgrep {
    /// Absolute path of the binary.
    pub path: PathBuf,
    /// First line of `rg --version`, when it could be read.
    pub version: Option<String>,
}

impl Ripgrep {
    /// The first `rg` on `PATH` and its version. Relative `PATH` entries are
    /// skipped, so a binary inside the scanned repository is never chosen.
    #[must_use]
    pub fn detect() -> Option<Self> {
        let path = find_program("rg")?;
        let version = std::process::Command::new(&path)
            .arg("--version")
            .stdin(Stdio::null())
            .output()
            .ok()
            .and_then(|output| {
                String::from_utf8_lossy(&output.stdout)
                    .lines()
                    .next()
                    .map(|line| line.trim().to_owned())
            })
            .filter(|line| !line.is_empty());
        Some(Self { path, version })
    }
}

impl Grep {
    /// Search with the `rg` at `rg`, or with `grep -r` when it is `None` or
    /// cannot be started.
    #[must_use]
    pub fn new(rg: Option<PathBuf>) -> Self {
        Self { rg }
    }
}

/// The arguments of one call.
struct Search<'a> {
    pattern: &'a str,
    glob: Option<&'a str>,
    file_type: Option<&'a str>,
    case_insensitive: bool,
    line_numbers: bool,
    after: Option<u64>,
    before: Option<u64>,
    context: Option<u64>,
    multiline: bool,
    mode: &'a str,
    head_limit: usize,
    offset: usize,
}

impl<'a> Search<'a> {
    fn parse(input: &'a Value) -> Result<Self, ToolError> {
        let pattern = input
            .get("pattern")
            .and_then(Value::as_str)
            .ok_or_else(|| ToolError::InvalidInput("'pattern' is required".into()))?;
        Ok(Self {
            pattern,
            glob: input.get("glob").and_then(Value::as_str),
            file_type: input.get("type").and_then(Value::as_str),
            case_insensitive: input
                .get("-i")
                .or_else(|| input.get("case_insensitive"))
                .and_then(Value::as_bool)
                .unwrap_or(false),
            line_numbers: input.get("-n").and_then(Value::as_bool).unwrap_or(true),
            after: input.get("-A").and_then(Value::as_u64),
            before: input.get("-B").and_then(Value::as_u64),
            context: input
                .get("-C")
                .or_else(|| input.get("context"))
                .or_else(|| input.get("context_lines"))
                .and_then(Value::as_u64),
            multiline: input
                .get("multiline")
                .and_then(Value::as_bool)
                .unwrap_or(false),
            mode: input
                .get("output_mode")
                .and_then(Value::as_str)
                .unwrap_or("files_with_matches"),
            head_limit: input
                .get("head_limit")
                .or_else(|| input.get("max_results"))
                .and_then(Value::as_u64)
                .map_or(DEFAULT_HEAD_LIMIT, saturating_usize),
            offset: saturating_usize(input.get("offset").and_then(Value::as_u64).unwrap_or(0)),
        })
    }

    /// `rg` arguments. The hidden-path globs come after the caller's glob,
    /// because the last matching glob wins; `--` keeps the pattern and the
    /// path from being read as flags.
    fn rg_args(&self, path: &str) -> Vec<OsString> {
        let mut args: Vec<OsString> = vec!["--color=never".into()];
        match self.mode {
            "count" => args.push("--count".into()),
            "content" => {
                if self.line_numbers {
                    args.push("--line-number".into());
                }
                args.push("--no-heading".into());
            }
            _ => args.push("--files-with-matches".into()),
        }
        if self.case_insensitive {
            args.push("-i".into());
        }
        if self.mode == "content" {
            if let Some(after) = self.after {
                args.push(format!("-A{after}").into());
            }
            if let Some(before) = self.before {
                args.push(format!("-B{before}").into());
            }
            if let Some(context) = self.context {
                args.push(format!("-C{context}").into());
            }
        }
        if self.multiline {
            args.push("--multiline".into());
            args.push("--multiline-dotall".into());
        }
        if let Some(file_type) = self.file_type {
            args.push("--type".into());
            args.push(file_type.into());
        }
        if let Some(glob) = self.glob {
            args.push("--glob".into());
            args.push(glob.into());
        }
        args.push("--glob=!.*".into());
        args.push("--glob=!**/.*/**".into());
        args.push("--".into());
        args.push(self.pattern.into());
        args.push(path.into());
        args
    }

    /// `grep -r` arguments with the same hidden-path exclusions, after the
    /// caller's include.
    fn grep_args(&self, path: &str) -> Vec<OsString> {
        let mut args: Vec<OsString> = vec!["-r".into(), "--color=never".into()];
        if self.line_numbers && self.mode == "content" {
            args.push("-n".into());
        }
        if self.case_insensitive {
            args.push("-i".into());
        }
        if self.mode == "files_with_matches" {
            args.push("-l".into());
        } else if self.mode == "count" {
            args.push("-c".into());
        }
        if let Some(glob) = self.glob {
            args.push("--include".into());
            args.push(glob.into());
        }
        args.push("--exclude-dir=.*".into());
        args.push("--exclude=.*".into());
        args.push("--".into());
        args.push(self.pattern.into());
        args.push(path.into());
        args
    }

    /// The result text for the search's standard output.
    fn format(&self, stdout: &str) -> String {
        let lines: Vec<&str> = stdout.lines().collect();
        let total = lines.len();
        let after_offset = lines.get(self.offset..).unwrap_or_default();
        let limit = if self.head_limit == 0 {
            after_offset.len()
        } else {
            self.head_limit
        };
        let truncated = after_offset.len() > limit;
        let shown = &after_offset[..after_offset.len().min(limit)];
        let mut result = shown.join("\n");
        if truncated {
            let _ = write!(
                result,
                "\n\n(Showing {limit} of {} results. Use a more specific pattern or increase head_limit.)",
                after_offset.len()
            );
        }
        if result.len() > MAX_RESULT_BYTES {
            let end = result.floor_char_boundary(MAX_RESULT_BYTES);
            result.truncate(end);
            let _ = write!(
                result,
                "\n\n(Output truncated at {MAX_RESULT_BYTES} bytes. Use a more specific pattern or a smaller head_limit.)"
            );
        }
        if result.is_empty() {
            result.push_str("No matches found.");
        }
        match self.mode {
            "files_with_matches" => format!("Found {total} matching files:\n{result}"),
            "content" => {
                let files = shown
                    .iter()
                    .filter_map(|line| line.split(':').next())
                    .collect::<HashSet<_>>()
                    .len();
                format!("Found {total} matches across {files} files:\n{result}")
            }
            _ => result,
        }
    }
}

#[async_trait::async_trait]
impl Tool for Grep {
    fn name(&self) -> &'static str {
        "Grep"
    }

    fn description(&self) -> &'static str {
        "Searches file contents using regular expressions. Powered by ripgrep."
    }

    fn input_schema(&self) -> Value {
        json!({
            "type": "object",
            "required": ["pattern"],
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Regular expression pattern to search for"
                },
                "path": {
                    "type": "string",
                    "description": "File or directory to search in"
                },
                "glob": {
                    "type": "string",
                    "description": "Glob pattern to filter files (e.g., \"*.rs\", \"*.{ts,tsx}\")"
                },
                "type": {
                    "type": "string",
                    "description": "File type to search (e.g., \"js\", \"py\", \"rust\")"
                },
                "-i": {
                    "type": "boolean",
                    "description": "Case-insensitive search",
                    "default": false
                },
                "-n": {
                    "type": "boolean",
                    "description": "Show line numbers in output (content mode only)",
                    "default": true
                },
                "-A": {
                    "type": "integer",
                    "description": "Lines to show after each match (content mode only)"
                },
                "-B": {
                    "type": "integer",
                    "description": "Lines to show before each match (content mode only)"
                },
                "-C": {
                    "type": "integer",
                    "description": "Lines of context around each match (content mode only)"
                },
                "context": {
                    "type": "integer",
                    "description": "Alias for -C"
                },
                "multiline": {
                    "type": "boolean",
                    "description": "Enable multiline matching (pattern can span lines)",
                    "default": false
                },
                "output_mode": {
                    "type": "string",
                    "enum": ["content", "files_with_matches", "count"],
                    "description": "Output mode: content (matching lines), files_with_matches (file paths), count (match counts)",
                    "default": "files_with_matches"
                },
                "head_limit": {
                    "type": "integer",
                    "description": "Limit output to first N lines/entries (default: 250, 0 for unlimited)"
                },
                "offset": {
                    "type": "integer",
                    "description": "Skip first N lines/entries before applying head_limit",
                    "default": 0
                }
            }
        })
    }

    async fn call(&self, input: &Value, scope: &ReadScope) -> Result<String, ToolError> {
        let search = Search::parse(input)?;
        let root = scope.root().to_string_lossy();
        let path = match input.get("path").and_then(Value::as_str) {
            Some(requested) => {
                let scoped = scope.resolve(requested)?;
                if scoped.canonical().is_none() {
                    // A path that does not resolve makes the search print
                    // nothing; it is not searched.
                    return Ok(search.format(""));
                }
                requested.to_owned()
            }
            None => root.into_owned(),
        };
        let stdout = self.run(&search, &path, scope.root()).await?;
        Ok(search.format(&String::from_utf8_lossy(&stdout)))
    }
}

impl Grep {
    /// The standard output of the search. The exit status is ignored: no
    /// match and a bad pattern both print nothing.
    async fn run(
        &self,
        search: &Search<'_>,
        path: &str,
        root: &Path,
    ) -> Result<Vec<u8>, ToolError> {
        if let Some(rg) = &self.rg
            && let Ok(output) = command(rg, search.rg_args(path), root).output().await
        {
            return Ok(output.stdout);
        }
        let grep = find_program("grep").ok_or_else(|| std::io::Error::from_raw_os_error(2));
        let output = match grep {
            Ok(grep) => command(&grep, search.grep_args(path), root).output().await,
            Err(error) => Err(error),
        };
        output.map(|output| output.stdout).map_err(|error| {
            ToolError::ExecutionFailed(format!(
                "Neither rg nor grep available: {error}. Install ripgrep: brew install ripgrep"
            ))
        })
    }
}

fn command(program: &Path, args: Vec<OsString>, root: &Path) -> Command {
    let mut command = Command::new(program);
    // A ripgrep config file could add flags such as `--follow`; the search
    // depends only on the call.
    command
        .env_remove("RIPGREP_CONFIG_PATH")
        .args(args)
        .current_dir(root)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .kill_on_drop(true);
    command
}

fn saturating_usize(value: u64) -> usize {
    usize::try_from(value).unwrap_or(usize::MAX)
}

/// The first executable `name` in an absolute `PATH` entry.
fn find_program(name: &str) -> Option<PathBuf> {
    let paths = std::env::var_os("PATH")?;
    std::env::split_paths(&paths)
        .filter(|dir| dir.is_absolute())
        .map(|dir| dir.join(name))
        .find(|candidate| is_executable(candidate))
}

#[cfg(unix)]
fn is_executable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    std::fs::metadata(path)
        .is_ok_and(|metadata| metadata.is_file() && metadata.permissions().mode() & 0o111 != 0)
}

#[cfg(not(unix))]
fn is_executable(path: &Path) -> bool {
    path.is_file()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn search(input: &Value) -> Search<'_> {
        Search::parse(input).unwrap()
    }

    #[test]
    fn rg_args_should_put_hidden_globs_after_the_caller_glob_and_end_with_operands() {
        let input = json!({"pattern": "-uu", "glob": ".env*", "output_mode": "content",
            "-i": true, "-A": 1, "-B": 2, "context": 3, "multiline": true, "type": "js"});
        let args: Vec<String> = search(&input)
            .rg_args("src")
            .into_iter()
            .map(|arg| arg.into_string().unwrap())
            .collect();
        assert_eq!(
            args,
            [
                "--color=never",
                "--line-number",
                "--no-heading",
                "-i",
                "-A1",
                "-B2",
                "-C3",
                "--multiline",
                "--multiline-dotall",
                "--type",
                "js",
                "--glob",
                ".env*",
                "--glob=!.*",
                "--glob=!**/.*/**",
                "--",
                "-uu",
                "src"
            ]
        );
    }

    #[test]
    fn context_flags_should_apply_only_in_content_mode() {
        let input = json!({"pattern": "x", "output_mode": "count", "-C": 2, "-n": false});
        let args = search(&input).rg_args(".");
        assert!(!args.iter().any(|arg| arg == "-C2"));
        assert_eq!(args[1], "--count");
    }

    #[test]
    fn grep_args_should_exclude_hidden_paths_after_the_include() {
        let input = json!({"pattern": "x", "glob": ".env*"});
        let args: Vec<String> = search(&input)
            .grep_args("p")
            .into_iter()
            .map(|arg| arg.into_string().unwrap())
            .collect();
        assert_eq!(
            args,
            [
                "-r",
                "--color=never",
                "-l",
                "--include",
                ".env*",
                "--exclude-dir=.*",
                "--exclude=.*",
                "--",
                "x",
                "p"
            ]
        );
    }

    #[test]
    fn format_should_page_and_summarize_by_mode() {
        let files = json!({"pattern": "x", "head_limit": 2, "offset": 1});
        assert_eq!(
            search(&files).format("a\nb\nc\nd\n"),
            "Found 4 matching files:\nb\nc\n\n(Showing 2 of 3 results. Use a more specific pattern or increase head_limit.)"
        );
        let content = json!({"pattern": "x", "output_mode": "content"});
        assert_eq!(
            search(&content).format("a:1:x\na:2:x\nb:1:x\n"),
            "Found 3 matches across 2 files:\na:1:x\na:2:x\nb:1:x"
        );
        let count = json!({"pattern": "x", "output_mode": "count"});
        assert_eq!(search(&count).format(""), "No matches found.");
        let unlimited = json!({"pattern": "x", "head_limit": 0, "offset": 9});
        assert_eq!(
            search(&unlimited).format("a\n"),
            "Found 1 matching files:\nNo matches found."
        );
    }

    #[test]
    fn format_should_cap_the_result_bytes() {
        let content = json!({"pattern": "x", "output_mode": "content", "head_limit": 0});
        let line = format!("a:1:{}", "x".repeat(MAX_RESULT_BYTES));
        let result = search(&content).format(&line);
        assert!(result.len() < MAX_RESULT_BYTES + 200);
        assert!(result.ends_with("or a smaller head_limit.)"));
    }

    #[test]
    fn legacy_names_should_be_read_when_the_new_ones_are_absent() {
        let input = json!({"pattern": "x", "case_insensitive": true, "context_lines": 4,
            "max_results": 7});
        let parsed = search(&input);
        assert!(parsed.case_insensitive);
        assert_eq!(parsed.context, Some(4));
        assert_eq!(parsed.head_limit, 7);
    }
}
