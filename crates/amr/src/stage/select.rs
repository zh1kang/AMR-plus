//! Deterministic relevance selectors and the signals they emit.
//!
//! Selection is pure: it takes a file's path and text and returns its signals.
//! The inventory walk calls it for every eligible file.

use std::path::{Path, PathBuf};

use regex::Regex;
use serde::{Deserialize, Serialize};
use tree_sitter::{Language, Parser};

/// Longest evidence snippet, in characters, before the ellipsis.
const EVIDENCE_CHARS: usize = 200;

/// Source language, derived from a file extension.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
#[allow(missing_docs)]
pub enum Lang {
    Python,
    JavaScript,
    TypeScript,
    Go,
    Rust,
    Ruby,
    Java,
    C,
    Cpp,
    Php,
    CSharp,
    Scala,
    Kotlin,
    Swift,
    Dart,
    Elixir,
}

impl Lang {
    /// The language of `path` by its extension, if classified.
    #[must_use]
    pub fn from_path(path: &Path) -> Option<Lang> {
        let ext = path.extension()?.to_str()?.to_ascii_lowercase();
        Some(match ext.as_str() {
            "py" | "pyi" => Lang::Python,
            "js" | "jsx" | "mjs" | "cjs" => Lang::JavaScript,
            "ts" | "tsx" => Lang::TypeScript,
            "go" => Lang::Go,
            "rs" => Lang::Rust,
            "rb" => Lang::Ruby,
            "java" => Lang::Java,
            "c" | "h" => Lang::C,
            "cc" | "cpp" | "cxx" | "hpp" | "hh" => Lang::Cpp,
            "php" | "php5" | "phtml" => Lang::Php,
            "cs" => Lang::CSharp,
            "scala" | "sc" => Lang::Scala,
            "kt" | "kts" => Lang::Kotlin,
            "swift" => Lang::Swift,
            "dart" => Lang::Dart,
            "ex" | "exs" => Lang::Elixir,
            _ => return None,
        })
    }

    /// The bundled tree-sitter grammar. Only Python and JavaScript have one;
    /// TypeScript is not parsed with the JavaScript grammar, which would
    /// misread type syntax.
    #[must_use]
    pub fn grammar(self) -> Option<Language> {
        match self {
            Lang::Python => Some(Language::from(tree_sitter_python::LANGUAGE)),
            Lang::JavaScript => Some(Language::from(tree_sitter_javascript::LANGUAGE)),
            _ => None,
        }
    }
}

/// A selector match: where it fired, which selector, and the evidence.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Signal {
    /// Path relative to the repository root.
    pub file: PathBuf,
    /// One-based line of the match start.
    pub line: Option<usize>,
    /// Byte offsets `[start, end)` of the match.
    pub byte_range: Option<(usize, usize)>,
    /// The selector that fired.
    pub selector_id: String,
    /// The matched line or node text.
    pub evidence: String,
}

/// How a selector decides relevance.
#[derive(Debug, Clone)]
pub enum Matcher {
    /// A regular expression over the file text.
    Lexical(Regex),
    /// Named syntax nodes, optionally filtered by a regular expression over
    /// the node text.
    Ast {
        /// Node kinds that match.
        node_kinds: Vec<String>,
        /// Filter on the node text.
        text: Option<Regex>,
    },
}

/// A validated selector.
#[derive(Debug, Clone)]
pub struct Selector {
    /// Unique identifier.
    pub id: String,
    /// Languages it applies to; empty means every file.
    pub langs: Vec<Lang>,
    /// Path prefix it applies to (component-wise).
    pub path_prefix: Option<PathBuf>,
    /// The matcher.
    pub matcher: Matcher,
}

impl Selector {
    /// Whether the language and path filters admit `rel`.
    #[must_use]
    pub fn in_scope(&self, rel: &Path) -> bool {
        let lang_ok = self.langs.is_empty()
            || Lang::from_path(rel).is_some_and(|lang| self.langs.contains(&lang));
        lang_ok
            && self
                .path_prefix
                .as_ref()
                .is_none_or(|prefix| rel.starts_with(prefix))
    }

    /// Signals of this selector over one file, sorted by start byte (stable).
    fn scan(&self, rel: &Path, text: &str) -> Vec<Signal> {
        if !self.in_scope(rel) {
            return Vec::new();
        }
        let mut signals = match &self.matcher {
            Matcher::Lexical(pattern) => self.lexical(rel, text, pattern),
            Matcher::Ast {
                node_kinds,
                text: filter,
            } => match Lang::from_path(rel).and_then(Lang::grammar) {
                Some(grammar) => self.ast(rel, text, &grammar, node_kinds, filter.as_ref()),
                None => Vec::new(),
            },
        };
        signals.sort_by_key(|signal| signal.byte_range.map_or(0, |range| range.0));
        signals
    }

    fn lexical(&self, rel: &Path, text: &str, pattern: &Regex) -> Vec<Signal> {
        let mut out = Vec::new();
        let mut line = 1;
        let mut previous = 0;
        let mut snippet: Option<(usize, String)> = None;
        let mut empty_match_line = 0;
        for found in pattern.find_iter(text) {
            line += text[previous..found.start()].matches('\n').count();
            previous = found.start();
            // A zero-width match marks a place, not text: one per line.
            if found.is_empty() {
                if empty_match_line == line {
                    continue;
                }
                empty_match_line = line;
            }
            let evidence = match &snippet {
                Some((cached, evidence)) if *cached == line => evidence.clone(),
                _ => {
                    let evidence = line_snippet(text, found.start());
                    snippet = Some((line, evidence.clone()));
                    evidence
                }
            };
            out.push(Signal {
                file: rel.to_path_buf(),
                line: Some(line),
                byte_range: Some((found.start(), found.end())),
                selector_id: self.id.clone(),
                evidence,
            });
        }
        out
    }

    fn ast(
        &self,
        rel: &Path,
        text: &str,
        grammar: &Language,
        node_kinds: &[String],
        filter: Option<&Regex>,
    ) -> Vec<Signal> {
        let mut parser = Parser::new();
        if parser.set_language(grammar).is_err() {
            return Vec::new();
        }
        let Some(tree) = parser.parse(text, None) else {
            return Vec::new();
        };
        let mut out = Vec::new();
        // Depth-first with an explicit stack: children are pushed in order, so
        // the last child is visited first. The caller's stable sort by start
        // byte decides the final order of equal starts.
        let mut stack = vec![tree.root_node()];
        while let Some(node) = stack.pop() {
            if node_kinds.iter().any(|kind| kind == node.kind()) {
                let end = node.end_byte().min(text.len());
                let node_text = text.get(node.start_byte()..end).unwrap_or_default();
                if filter.is_none_or(|re| re.is_match(node_text)) {
                    out.push(Signal {
                        file: rel.to_path_buf(),
                        line: Some(node.start_position().row + 1),
                        byte_range: Some((node.start_byte(), end)),
                        selector_id: self.id.clone(),
                        evidence: truncate(node_text.trim(), EVIDENCE_CHARS),
                    });
                }
            }
            for index in 0..node.child_count() {
                if let Some(child) = node.child(index) {
                    stack.push(child);
                }
            }
        }
        out
    }
}

/// Every selector's signals for one file, ordered by `(byte_range,
/// selector_id)`; empty when nothing matched.
#[must_use]
pub fn signals_for_file(selectors: &[Selector], rel: &Path, text: &str) -> Vec<Signal> {
    let mut signals: Vec<Signal> = selectors
        .iter()
        .flat_map(|selector| selector.scan(rel, text))
        .collect();
    signals.sort_by(|a, b| {
        a.byte_range
            .cmp(&b.byte_range)
            .then_with(|| a.selector_id.cmp(&b.selector_id))
    });
    signals
}

fn line_snippet(text: &str, byte: usize) -> String {
    let byte = byte.min(text.len());
    let start = text[..byte].rfind('\n').map_or(0, |index| index + 1);
    let end = text[byte..]
        .find('\n')
        .map_or(text.len(), |index| byte + index);
    truncate(text[start..end].trim(), EVIDENCE_CHARS)
}

fn truncate(text: &str, max_chars: usize) -> String {
    match text.char_indices().nth(max_chars) {
        None => text.to_string(),
        Some((end, _)) => format!("{}…", &text[..end]),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lexical(id: &str, pattern: &str) -> Selector {
        Selector {
            id: id.into(),
            langs: Vec::new(),
            path_prefix: None,
            matcher: Matcher::Lexical(Regex::new(pattern).expect("pattern")),
        }
    }

    #[test]
    fn lexical_should_report_one_based_lines_and_trimmed_evidence() {
        let signals =
            signals_for_file(&[lexical("r", "exec")], Path::new("a.js"), "x\n  exec(y)\n");
        assert_eq!(
            signals,
            vec![Signal {
                file: "a.js".into(),
                line: Some(2),
                byte_range: Some((4, 8)),
                selector_id: "r".into(),
                evidence: "exec(y)".into(),
            }]
        );
    }

    #[test]
    fn lexical_should_keep_one_zero_width_match_per_line() {
        let signals = signals_for_file(&[lexical("r", r"\b")], Path::new("a.txt"), "ab cd\nef");
        let lines: Vec<_> = signals.iter().map(|s| s.line).collect();
        assert_eq!(lines, vec![Some(1), Some(2)]);
    }

    #[test]
    fn signals_should_break_equal_ranges_by_selector_id() {
        let signals = signals_for_file(
            &[lexical("b", "x"), lexical("a", "x")],
            Path::new("f.py"),
            "x",
        );
        let ids: Vec<_> = signals.iter().map(|s| s.selector_id.as_str()).collect();
        assert_eq!(ids, vec!["a", "b"]);
    }

    #[test]
    fn evidence_should_be_cut_to_two_hundred_characters_plus_an_ellipsis() {
        let line = "x".repeat(250);
        let signals = signals_for_file(&[lexical("r", "x+")], Path::new("f"), &line);
        assert_eq!(signals[0].evidence.chars().count(), 201);
    }

    #[test]
    fn ast_selector_should_match_python_calls_by_text() {
        let selector = Selector {
            id: "call".into(),
            langs: vec![Lang::Python],
            path_prefix: None,
            matcher: Matcher::Ast {
                node_kinds: vec!["call".into()],
                text: Some(Regex::new("eval").expect("pattern")),
            },
        };
        let signals = signals_for_file(&[selector], Path::new("a.py"), "x = eval(y)\nprint(1)\n");
        assert_eq!(signals.len(), 1);
        assert_eq!(signals[0].evidence, "eval(y)");
    }

    #[test]
    fn path_prefix_should_compare_components() {
        let mut selector = lexical("r", "x");
        selector.path_prefix = Some("src".into());
        assert!(selector.in_scope(Path::new("src/a.py")));
        assert!(!selector.in_scope(Path::new("srcx/a.py")));
    }
}
