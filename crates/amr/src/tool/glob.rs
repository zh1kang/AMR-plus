//! `Glob`: files that match a pattern, newest first.

use std::cmp::Reverse;
use std::fmt::Write as _;
use std::path::{Path, PathBuf};
use std::time::SystemTime;

use serde_json::{Value, json};

use super::{ReadScope, Tool};
use crate::error::ToolError;

/// Most paths listed.
const MAX_RESULTS: usize = 500;

/// Most directory entries one call visits.
const MAX_VISITED: usize = 1_000_000;

/// Lists files under the read scope that match a glob pattern.
pub struct Glob;

#[async_trait::async_trait]
impl Tool for Glob {
    fn name(&self) -> &'static str {
        "Glob"
    }

    fn description(&self) -> &'static str {
        "Finds files matching a glob pattern. Returns paths sorted by modification time."
    }

    fn input_schema(&self) -> Value {
        json!({
            "type": "object",
            "required": ["pattern"],
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Glob pattern (e.g., \"**/*.rs\", \"src/**/*.toml\")"
                },
                "path": {
                    "type": "string",
                    "description": "Directory to search in (defaults to cwd)"
                }
            }
        })
    }

    fn check(&self, input: &Value, scope: &ReadScope) -> Result<(), ToolError> {
        scope.check_paths(input)?;
        // A base that does not resolve is checked as written, so a `..` in it
        // could start the walk outside the scope.
        if let Some(path) = input.get("path").and_then(Value::as_str)
            && Path::new(path)
                .components()
                .any(|part| part == std::path::Component::ParentDir)
        {
            return Err(super::OutsideScope(path.to_owned()).into());
        }
        if let Some(pattern) = input.get("pattern").and_then(Value::as_str)
            && super::scope::glob_pattern_escapes(pattern)
        {
            return Err(ToolError::PermissionDenied(format!(
                "glob pattern may not escape the scan scope: {pattern}"
            )));
        }
        Ok(())
    }

    async fn call(&self, input: &Value, scope: &ReadScope) -> Result<String, ToolError> {
        let pattern = input
            .get("pattern")
            .and_then(Value::as_str)
            .ok_or_else(|| ToolError::InvalidInput("'pattern' is required".into()))?;
        self.check(input, scope)?;
        let root = scope.root().to_string_lossy().into_owned();
        let base = input
            .get("path")
            .and_then(Value::as_str)
            .map_or_else(|| root.clone(), str::to_owned);
        // The pattern as written, relative to the base; syntax errors report
        // positions in this text.
        let written = format!("{base}/{pattern}");
        glob::Pattern::new(&written)
            .map_err(|error| ToolError::InvalidInput(format!("Invalid glob pattern: {error}")))?;
        let entries = if base.is_empty() {
            // The written pattern starts at the file system root, outside
            // the scope, so it lists nothing.
            Vec::new()
        } else {
            matches(scope, &root, &written, Path::new(&base))?
        };
        Ok(listing(entries))
    }
}

/// Files that `written` matches, as the caller would name them: relative
/// patterns resolve against the root and are listed relative to it.
fn matches(
    scope: &ReadScope,
    root: &str,
    written: &str,
    base: &Path,
) -> Result<Vec<(String, SystemTime)>, ToolError> {
    let relative = !written.starts_with('/');
    let full = if relative {
        // A relative glob drops leading `./` segments from its matches.
        let rest = written.trim_start_matches("./");
        format!("{}/{rest}", glob::Pattern::escape(root))
    } else {
        written.to_owned()
    };
    let prefix = format!("{root}/");
    let pattern = glob::Pattern::new(&full)
        .map_err(|error| ToolError::InvalidInput(format!("Invalid glob pattern: {error}")))?;
    let start = if relative { Path::new(root) } else { base };
    Ok(walk(&pattern, start)
        .into_iter()
        .filter(|path| path.is_file() && scope.allows(path))
        .filter_map(|path: PathBuf| {
            let modified = std::fs::metadata(&path).ok()?.modified().ok()?;
            let shown = path.display().to_string();
            let shown = match shown.strip_prefix(&prefix) {
                Some(rest) if relative => rest.to_owned(),
                _ => shown,
            };
            Some((shown, modified))
        })
        .collect())
}

/// Files under `start` whose full path matches `pattern`, as `glob::glob`
/// finds them, except that a directory link back into its own path is not
/// entered again and the walk stops after [`MAX_VISITED`] entries. Hidden
/// entries are outside the read scope and are skipped.
fn walk(pattern: &glob::Pattern, start: &Path) -> Vec<PathBuf> {
    let options = glob::MatchOptions {
        case_sensitive: true,
        require_literal_separator: true,
        require_literal_leading_dot: false,
    };
    let mut walk = Walk {
        pattern,
        options,
        ancestors: start.canonicalize().into_iter().collect(),
        budget: MAX_VISITED,
        found: Vec::new(),
    };
    walk.visit(start);
    walk.found
}

struct Walk<'a> {
    pattern: &'a glob::Pattern,
    options: glob::MatchOptions,
    ancestors: Vec<PathBuf>,
    budget: usize,
    found: Vec<PathBuf>,
}

impl Walk<'_> {
    fn visit(&mut self, dir: &Path) {
        let Ok(entries) = std::fs::read_dir(dir) else {
            return;
        };
        for entry in entries.flatten() {
            if self.budget == 0 {
                return;
            }
            self.budget -= 1;
            if entry.file_name().as_encoded_bytes().first() == Some(&b'.') {
                continue;
            }
            let path = entry.path();
            if path.is_dir() {
                let Ok(canonical) = path.canonicalize() else {
                    continue;
                };
                if self.ancestors.contains(&canonical) {
                    continue;
                }
                self.ancestors.push(canonical);
                self.visit(&path);
                self.ancestors.pop();
            } else if self.pattern.matches_path_with(&path, self.options) {
                self.found.push(path);
            }
        }
    }
}

/// Newest first, ties by path, at most [`MAX_RESULTS`].
fn listing(mut entries: Vec<(String, SystemTime)>) -> String {
    entries.sort_by(|a, b| Reverse(a.1).cmp(&Reverse(b.1)).then_with(|| a.0.cmp(&b.0)));
    let total = entries.len();
    let shown: Vec<&str> = entries
        .iter()
        .take(MAX_RESULTS)
        .map(|(path, _)| path.as_str())
        .collect();
    let mut output = format!("Found {total} files:\n{}", shown.join("\n"));
    if total > MAX_RESULTS {
        let _ = write!(output, "\n\n(Showing {MAX_RESULTS} of {total} files)");
    }
    output
}

#[cfg(test)]
mod tests {
    use std::time::{Duration, UNIX_EPOCH};

    use super::*;

    fn at(seconds: u64) -> SystemTime {
        UNIX_EPOCH + Duration::from_secs(seconds)
    }

    #[test]
    fn listing_should_sort_newest_first_with_a_path_tie_break() {
        let entries = vec![
            ("b".to_owned(), at(5)),
            ("c".to_owned(), at(9)),
            ("a".to_owned(), at(5)),
        ];
        assert_eq!(listing(entries), "Found 3 files:\nc\na\nb");
    }

    #[test]
    fn listing_should_cap_at_the_limit() {
        let entries = (0..501).map(|i| (format!("{i:03}"), at(1))).collect();
        let out = listing(entries);
        assert!(out.starts_with("Found 501 files:\n000\n"));
        assert!(out.ends_with("499\n\n(Showing 500 of 501 files)"));
    }

    #[test]
    fn check_should_refuse_a_base_with_a_parent_component() {
        let dir = tempfile::tempdir().unwrap();
        let scope = ReadScope::new(dir.path()).unwrap();
        let root = scope.root().display().to_string();
        for path in ["../*", "src/../..", &format!("{root}/../x")] {
            let input = json!({"pattern": "**/*.txt", "path": path});
            assert!(Glob.check(&input, &scope).is_err(), "{path}");
        }
        assert!(Glob.check(&json!({"pattern": "*.txt"}), &scope).is_ok());
    }

    #[test]
    #[cfg(unix)]
    fn walk_should_end_in_a_directory_link_loop() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path().canonicalize().unwrap();
        std::fs::write(root.join("x.txt"), "x").unwrap();
        for name in ["a", "b"] {
            std::os::unix::fs::symlink(&root, root.join(name)).unwrap();
        }
        let pattern = glob::Pattern::new(&format!("{}/**/*.txt", root.display())).unwrap();
        let found = walk(&pattern, &root);
        assert_eq!(found, vec![root.join("x.txt")]);
    }

    #[test]
    fn listing_should_keep_the_newline_when_empty() {
        assert_eq!(listing(Vec::new()), "Found 0 files:\n");
    }
}
