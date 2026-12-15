//! The investigation ledger: what the first pass read and reported, built
//! without a model call and rendered as planner prompt text.

use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;
use serde::{Deserialize, Serialize};

use super::REFINE_PROTOCOL;
use crate::finding::Finding;

/// Size limit of the rendered ledger, about 6,000 tokens.
const LEDGER_CHAR_LIMIT: usize = 24_000;
/// First-pass findings kept in the ledger, most confident first.
const MAX_LEDGER_FINDINGS: usize = 150;
/// Already-reported lines given to one refinement worker.
const MAX_REPORTED_PER_WORKER: usize = 40;

/// Extensions of reviewable source: code, templates and configuration that
/// reaches runtime. Documentation, data and lock files are left out.
const SOURCE_EXTENSIONS: &[&str] = &[
    "py",
    "pyi",
    "js",
    "jsx",
    "mjs",
    "cjs",
    "ts",
    "tsx",
    "go",
    "rs",
    "rb",
    "java",
    "c",
    "h",
    "cc",
    "cpp",
    "cxx",
    "hpp",
    "hh",
    "php",
    "php5",
    "phtml",
    "cs",
    "scala",
    "sc",
    "kt",
    "kts",
    "swift",
    "dart",
    "ex",
    "exs",
    "vue",
    "svelte",
    "jsp",
    "jspx",
    "jsf",
    "xhtml",
    "ftl",
    "vm",
    "ejs",
    "hbs",
    "handlebars",
    "pug",
    "jade",
    "erb",
    "twig",
    "html",
    "htm",
    "xml",
    "yml",
    "yaml",
    "properties",
    "conf",
    "ini",
    "toml",
    "sql",
    "sh",
    "groovy",
    "gradle",
];

const VENDORED_DIRS: &[&str] = &[
    "node_modules",
    "bower_components",
    "jspm_packages",
    "vendor",
    "vendors",
    "third_party",
    "third-party",
    "thirdparty",
    "webjars",
];

const GENERATED_SUFFIXES: &[&str] = &[
    ".min.js",
    ".min.css",
    ".js.map",
    ".css.map",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
];

// Constant patterns; the tests below compile them.
#[allow(clippy::expect_used)]
static TEST_DIR: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)^(tests?|__tests__|specs?|e2e|testing|test-?utils?|testdata|fixtures?)$|(^|[-_])(e2e|tests?|it)([-_]|$)")
        .expect("valid test directory pattern")
});
#[allow(clippy::expect_used)]
static TEST_FILE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"((Test|Tests|IT)\.(java|kt|scala)|\.(spec|test)\.[cm]?[jt]sx?|_test\.(go|py)|^test_[^/]*\.py)$")
        .expect("valid test file pattern")
});

/// Test, vendored or generated code by path.
#[must_use]
pub fn is_test_or_vendored(rel: &Path) -> bool {
    let parts: Vec<String> = rel
        .components()
        .map(|part| part.as_os_str().to_string_lossy().into_owned())
        .collect();
    let Some((name, dirs)) = parts.split_last() else {
        return false;
    };
    dirs.iter().any(|dir| {
        TEST_DIR.is_match(dir) || VENDORED_DIRS.contains(&dir.to_ascii_lowercase().as_str())
    }) || TEST_FILE.is_match(name)
        || GENERATED_SUFFIXES
            .iter()
            .any(|suffix| name.to_ascii_lowercase().ends_with(suffix))
}

/// Whether the ledger counts `path` as reviewable application source.
#[must_use]
pub fn in_scope(path: &Path) -> bool {
    !is_test_or_vendored(path)
        && path
            .extension()
            .and_then(|ext| ext.to_str())
            .is_some_and(|ext| SOURCE_EXTENSIONS.contains(&ext.to_ascii_lowercase().as_str()))
}

/// What the ledger is built from.
pub struct LedgerInput<'a> {
    /// Eligible inventory paths, in inventory order.
    pub eligible: Vec<&'a Path>,
    /// Repository-relative files the first pass read without an error.
    pub files_read: &'a BTreeSet<String>,
    /// First-pass assignments without an accepted result, with their files.
    pub unresolved: Vec<(String, Vec<String>)>,
    /// First-pass findings, judged and sorted.
    pub findings: &'a [Finding],
}

/// One ledger finding. Fields are in artifact (alphabetical) order.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct LedgerFinding {
    /// Confidence; a non-finite value is recorded as 0.
    pub confidence: f64,
    /// Uppercase CWE.
    pub cwe: Option<String>,
    /// Repository-relative path.
    pub file: String,
    /// Line range.
    pub line_range: Option<(usize, usize)>,
    /// Title.
    pub title: String,
}

impl LedgerFinding {
    /// `file:lines CWE title confidence`.
    #[must_use]
    pub fn line(&self) -> String {
        let place = match self.line_range {
            Some((start, end)) if end > start => format!("{}:{start}-{end}", self.file),
            Some((start, _)) => format!("{}:{start}", self.file),
            None => self.file.clone(),
        };
        let cwe = self.cwe.as_deref().unwrap_or("CWE-?");
        let title = self.title.split_whitespace().collect::<Vec<_>>().join(" ");
        let title: String = title.chars().take(160).collect();
        format!("{place} {cwe} {title} {:.2}", self.confidence)
    }
}

/// Read and unread in-scope files of one directory.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DirectoryCount {
    /// Directory, `.` for the root.
    pub directory: String,
    /// Files read.
    pub read: usize,
    /// Files never read.
    pub unread: usize,
}

/// A first-pass assignment without an accepted result.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct UnresolvedShard {
    /// Its files.
    pub files: Vec<String>,
    /// Its id.
    pub shard_id: String,
}

/// What the first pass covered and reported. Fields are in artifact order.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Ledger {
    /// In-scope directories, most unread files first.
    pub directories: Vec<DirectoryCount>,
    /// Distinct files read, in scope or not.
    pub files_read: usize,
    /// Deduplicated by place and CWE, most confident first, capped.
    pub findings: Vec<LedgerFinding>,
    /// Deduplicated findings left out by the cap.
    pub findings_over_cap: usize,
    /// First-pass findings before deduplication.
    pub findings_total: usize,
    /// Eligible in-scope source files.
    pub in_scope_files: usize,
    /// [`REFINE_PROTOCOL`].
    pub protocol: u32,
    /// In-scope files read.
    pub read_in_scope: usize,
    /// In-scope files never read, in inventory order.
    pub unread_in_scope: Vec<String>,
    /// First-pass assignments without an accepted result.
    pub unresolved_shards: Vec<UnresolvedShard>,
}

impl Ledger {
    /// Build the ledger.
    #[must_use]
    pub fn build(input: &LedgerInput<'_>) -> Self {
        let scope: Vec<&Path> = input
            .eligible
            .iter()
            .copied()
            .filter(|path| in_scope(path))
            .collect();
        let mut directories: BTreeMap<String, (usize, usize)> = BTreeMap::new();
        let mut unread = Vec::new();
        let mut read_in_scope = 0;
        for path in &scope {
            let key = path.to_string_lossy().replace('\\', "/");
            let directory = path
                .parent()
                .map(|parent| parent.to_string_lossy().replace('\\', "/"))
                .filter(|parent| !parent.is_empty())
                .unwrap_or_else(|| ".".into());
            let entry = directories.entry(directory).or_default();
            if input.files_read.contains(&key) {
                read_in_scope += 1;
                entry.0 += 1;
            } else {
                unread.push(key);
                entry.1 += 1;
            }
        }
        let mut directories: Vec<DirectoryCount> = directories
            .into_iter()
            .map(|(directory, (read, unread))| DirectoryCount {
                directory,
                read,
                unread,
            })
            .collect();
        directories.sort_by(|a, b| {
            b.unread
                .cmp(&a.unread)
                .then(b.read.cmp(&a.read))
                .then(a.directory.cmp(&b.directory))
        });

        let (findings, findings_over_cap) = best_findings(input.findings);
        Self {
            directories,
            files_read: input.files_read.len(),
            findings,
            findings_over_cap,
            findings_total: input.findings.len(),
            in_scope_files: scope.len(),
            protocol: REFINE_PROTOCOL,
            read_in_scope,
            unread_in_scope: unread,
            unresolved_shards: input
                .unresolved
                .iter()
                .map(|(shard_id, files)| UnresolvedShard {
                    files: files.clone(),
                    shard_id: shard_id.clone(),
                })
                .collect(),
        }
    }

    /// The ledger as prompt text within [`LEDGER_CHAR_LIMIT`]. Sections keep
    /// a fixed order; when the text is too long, the unread file list is cut
    /// first, then the directories, the findings and the unresolved shards,
    /// each from its end. Every cut is stated in the text.
    #[must_use]
    pub fn render(&self) -> String {
        let mut keep = [
            self.unresolved_shards.len(),
            self.findings.len(),
            self.directories.len(),
            self.unread_in_scope.len(),
        ];
        for list in [3, 2, 1, 0] {
            while keep[list] > 0 && self.render_with(keep).len() > LEDGER_CHAR_LIMIT {
                keep[list] -= (keep[list] / 8).max(1);
            }
        }
        self.render_with(keep)
    }

    fn render_with(&self, [shards, findings, directories, unread]: [usize; 4]) -> String {
        use std::fmt::Write;
        let mut text =
            String::from("INVESTIGATION LEDGER (what the first pass read and reported)\n");
        // Writing to a String cannot fail.
        let _ = writeln!(
            text,
            "In-scope source files: {}. Read by the first pass: {}. Never read: {}. Distinct files read in total: {}.",
            self.in_scope_files,
            self.read_in_scope,
            self.unread_in_scope.len(),
            self.files_read
        );
        let mut cuts = Vec::new();
        let _ = writeln!(
            text,
            "\nFirst-pass shards without an accepted result: {}",
            self.unresolved_shards.len()
        );
        for shard in self.unresolved_shards.iter().take(shards) {
            let _ = writeln!(text, "- {}: {}", shard.shard_id, shard.files.join(", "));
        }
        if shards < self.unresolved_shards.len() {
            cuts.push(format!(
                "{} unresolved shards",
                self.unresolved_shards.len() - shards
            ));
        }
        let _ = writeln!(
            text,
            "\nFirst-pass findings (file:lines CWE title confidence), deduplicated, most confident first; {} reported before deduplication:",
            self.findings_total
        );
        for finding in self.findings.iter().take(findings) {
            let _ = writeln!(text, "- {}", finding.line());
        }
        if self.findings_over_cap > 0 {
            cuts.push(format!(
                "{} findings over the cap of {MAX_LEDGER_FINDINGS}",
                self.findings_over_cap
            ));
        }
        if findings < self.findings.len() {
            cuts.push(format!(
                "{} least confident findings",
                self.findings.len() - findings
            ));
        }
        text.push_str(
            "\nIn-scope files per directory (directory: read/never read), most unread first:\n",
        );
        for directory in self.directories.iter().take(directories) {
            let _ = writeln!(
                text,
                "- {}: {}/{}",
                directory.directory, directory.read, directory.unread
            );
        }
        if directories < self.directories.len() {
            cuts.push(format!(
                "{} directories",
                self.directories.len() - directories
            ));
        }
        text.push_str("\nIn-scope files the first pass never read:\n");
        for path in self.unread_in_scope.iter().take(unread) {
            let _ = writeln!(text, "- {path}");
        }
        if unread < self.unread_in_scope.len() {
            cuts.push(format!(
                "{} never-read files (counted per directory above)",
                self.unread_in_scope.len() - unread
            ));
        }
        if !cuts.is_empty() {
            let _ = writeln!(
                text,
                "\nThis ledger is truncated to fit; left out: {}.",
                cuts.join("; ")
            );
        }
        text
    }

    /// The ledger's finding lines that name one of `files`.
    #[must_use]
    pub fn reported_in(&self, files: &[String]) -> Vec<String> {
        self.findings
            .iter()
            .filter(|finding| files.contains(&finding.file))
            .take(MAX_REPORTED_PER_WORKER)
            .map(LedgerFinding::line)
            .collect()
    }
}

/// The `ledger.json` record. Fields are in artifact order.
#[derive(Debug, Serialize)]
pub struct LedgerRecord<'a> {
    /// `text_chars / 4`.
    pub approx_tokens: usize,
    /// The structured ledger.
    pub ledger: &'a Ledger,
    /// [`REFINE_PROTOCOL`].
    pub protocol: u32,
    /// The rendered text.
    pub text: &'a str,
    /// Bytes of the rendered text.
    pub text_chars: usize,
}

impl<'a> LedgerRecord<'a> {
    /// The record of `ledger` rendered as `text`.
    #[must_use]
    pub fn new(ledger: &'a Ledger, text: &'a str) -> Self {
        Self {
            approx_tokens: text.len() / 4,
            ledger,
            protocol: REFINE_PROTOCOL,
            text,
            text_chars: text.len(),
        }
    }
}

/// Findings deduplicated by file, start line and uppercase CWE (the more
/// confident one wins, the first on a tie), sorted most confident first and
/// capped; with the count left out by the cap.
fn best_findings(findings: &[Finding]) -> (Vec<LedgerFinding>, usize) {
    let mut best: BTreeMap<(String, Option<usize>, String), LedgerFinding> = BTreeMap::new();
    for finding in findings {
        let cwe = finding.cwe.as_deref().map(str::to_ascii_uppercase);
        let key = (
            finding.file.clone(),
            finding.line_range.map(|(start, _)| start),
            cwe.clone().unwrap_or_default(),
        );
        let candidate = LedgerFinding {
            confidence: if finding.confidence.is_finite() {
                finding.confidence
            } else {
                0.0
            },
            cwe,
            file: finding.file.clone(),
            line_range: finding.line_range,
            title: finding.title.clone(),
        };
        match best.get(&key) {
            Some(kept) if kept.confidence >= candidate.confidence => {}
            _ => {
                best.insert(key, candidate);
            }
        }
    }
    let mut kept: Vec<LedgerFinding> = best.into_values().collect();
    kept.sort_by(|a, b| {
        b.confidence
            .total_cmp(&a.confidence)
            .then(a.file.cmp(&b.file))
            .then(a.line_range.cmp(&b.line_range))
            .then(a.cwe.cmp(&b.cwe))
    });
    let over_cap = kept.len().saturating_sub(MAX_LEDGER_FINDINGS);
    kept.truncate(MAX_LEDGER_FINDINGS);
    (kept, over_cap)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_and_vendored_paths_should_be_out_of_scope() {
        for path in [
            "tests/a.py",
            "src/__tests__/a.js",
            "app/a.spec.ts",
            "pkg/a_test.go",
            "test_x.py",
            "web/node_modules/x/a.js",
            "static/app.min.js",
            "src/it-utils/a.java",
            "src/FooTest.java",
        ] {
            assert!(!in_scope(Path::new(path)), "{path}");
        }
        for path in [
            "src/app.js",
            "views/a.ejs",
            "config/db.yml",
            "src/testing_tool.py",
        ] {
            assert!(in_scope(Path::new(path)), "{path}");
        }
        assert!(!in_scope(Path::new("README.md")));
    }

    #[test]
    fn render_should_cut_unread_files_first_and_say_so() {
        let unread: Vec<String> = (0..3_000).map(|n| format!("src/file{n:05}.js")).collect();
        let ledger = Ledger {
            directories: vec![],
            files_read: 0,
            findings: vec![],
            findings_over_cap: 0,
            findings_total: 0,
            in_scope_files: unread.len(),
            protocol: REFINE_PROTOCOL,
            read_in_scope: 0,
            unread_in_scope: unread,
            unresolved_shards: vec![],
        };
        let text = ledger.render();
        assert!(text.len() <= LEDGER_CHAR_LIMIT);
        assert!(text.contains("never-read files (counted per directory above)."));
    }
}
