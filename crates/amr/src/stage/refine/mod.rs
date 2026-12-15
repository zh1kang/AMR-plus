//! Feedback-guided refinement after the first Map pass: a ledger of what Map
//! read and reported, a planner that asks a few targeted investigations, and
//! one worker per investigation. Refinement only adds findings.

pub mod ledger;
pub mod run;

use std::collections::BTreeSet;
use std::fmt::Write;
use std::path::Path;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::answer::extract_json_value;
use crate::digest::sha256_hex;
use crate::error::PlanError;
use crate::stage::plan::SEVERITY_RUBRIC;

/// Version of the ledger, prompts and reuse rules.
pub const REFINE_PROTOCOL: u32 = 3;
/// Investigations a planner may ask when none is configured.
pub const DEFAULT_MAX_QUESTIONS: usize = 6;
/// The most investigations one refinement may ask.
pub const MAX_QUESTIONS_LIMIT: usize = 20;

const MAX_START_FILES: usize = 8;
const MAX_QUESTION_CHARS: usize = 1_000;
const MAX_PROPERTY_CHARS: usize = 400;
const MAX_WHY_CHARS: usize = 600;

/// Settings of a refinement pass, as `config.json` records them (fields in
/// artifact order).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RefineConfig {
    /// Dollar cap on the planner and workers together.
    pub budget_usd: f64,
    /// Most investigations the planner may ask.
    pub max_questions: usize,
    /// Withhold what the first pass read and reported: the planner gets no
    /// ledger, and a worker gets no finding of its start files.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub no_ledger: bool,
    /// Model of the planner; the Map model otherwise.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub planner_model: Option<String>,
    /// Prices of the planner; when set, the planner is outside the cap.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub planner_prices: Option<Prices>,
    /// Reasoning effort of the planner.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub planner_reasoning_effort: Option<String>,
    /// Build the ledger and planner prompt, then stop with no model call.
    pub preview: bool,
    /// Dollars per million input, cached-input and output tokens.
    pub prices: Prices,
}

impl RefineConfig {
    /// Whether the planner has any setting of its own.
    #[must_use]
    pub fn own_planner(&self) -> bool {
        self.planner_model.is_some()
            || self.planner_reasoning_effort.is_some()
            || self.planner_prices.is_some()
    }
}

/// Dollars per million input, cached-input and output tokens. Cache writes
/// are priced as input.
pub type Prices = [f64; 3];

/// The dollar cost of `[input, cached input, output, cache write]` tokens.
#[must_use]
pub fn priced([input_price, cached_price, output_price]: Prices, tokens: [u64; 4]) -> f64 {
    let [input, cached, output, write] = tokens;
    ((input + write) as f64 * input_price
        + cached as f64 * cached_price
        + output as f64 * output_price)
        / 1e6
}

/// One investigation a planner asks. Fields are in artifact order.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Investigation {
    /// The security property under test.
    pub property: String,
    /// What the worker must find out.
    pub question: String,
    /// Repository-relative files where the worker starts.
    pub start_files: Vec<String>,
    /// Why the ledger does not already cover it.
    pub why_distinct: String,
}

const PLANNER_PREAMBLE: &str = "\
You plan a refinement pass of a defensive security review. A first pass split the
repository into shards, and one worker read each shard's selected code and reported
findings. The ledger below states what the first pass read and reported. You may read
the code with the read-only tools to check an idea before you propose it.";

const PLANNER_PREAMBLE_NO_LEDGER: &str = "\
You plan a refinement pass of a defensive security review. A first pass split the
repository into shards, and one worker read each shard's selected code and reported
findings. No record of what the first pass read or reported is available. You may read
the code with the read-only tools to check an idea before you propose it.";

/// Final no-tools turn of a refinement planner.
pub const PLANNER_WRAP_UP_PROMPT: &str = "You have reached the exploration limit and no tools are available for this final turn. Based on what you already explored in this conversation, return the investigations as a single JSON object matching the required schema ({\"investigations\": [...]}). An empty list is valid. Do not call any tools.";

/// The refinement planner prompt.
#[must_use]
pub fn planner_prompt(task: &str, repo: &Path, ledger_text: &str, max_questions: usize) -> String {
    format!(
        "{PLANNER_PREAMBLE}\n\nTASK:\n{task}\n\nREPOSITORY ROOT: {root}\n\n{ledger_text}\n\
Propose at most {max_questions} investigations for fresh workers, each aimed at vulnerabilities the \
first pass missed. Each investigation must do one of these:\n\
- ask whether one security property holds across the repository or across a group of related files, \
for example who may call a handler and what it checks, where a value crosses a trust boundary, or how \
configuration reaches runtime;\n\
- cover in-scope code that the first pass never read.\n\
Do not repeat work that the ledger shows as already investigated or reported. Each investigation must \
differ from the others. Propose only investigations you expect to find a vulnerability; there is no \
quota, and an empty list is a valid answer.\n\n\
Respond with ONLY a single fenced ```json block matching this schema:\n\
{{\"investigations\": [ {{\"question\": string, \"property\": string, \"start_files\": [string], \
\"why_distinct\": string}} ]}}\n\
question: what the worker must find out. property: the security property under test. start_files: 1 to \
{MAX_START_FILES} existing repository-relative files where the worker starts. why_distinct: why the \
ledger does not already cover it. Ask defensive questions only; do not include payloads or exploit steps.",
        root = repo.display(),
    )
}

/// The refinement planner prompt of a pass without a ledger: the text of
/// [`planner_prompt`] with the ledger removed and with the sentences that
/// name the ledger removed or reworded.
#[must_use]
pub fn planner_prompt_without_ledger(task: &str, repo: &Path, max_questions: usize) -> String {
    format!(
        "{PLANNER_PREAMBLE_NO_LEDGER}\n\nTASK:\n{task}\n\nREPOSITORY ROOT: {root}\n\n\
Propose at most {max_questions} investigations for fresh workers, each aimed at vulnerabilities the \
first pass missed. Each investigation must do one of these:\n\
- ask whether one security property holds across the repository or across a group of related files, \
for example who may call a handler and what it checks, where a value crosses a trust boundary, or how \
configuration reaches runtime;\n\
- cover in-scope code that the first pass may not have read.\n\
Each investigation must \
differ from the others. Propose only investigations you expect to find a vulnerability; there is no \
quota, and an empty list is a valid answer.\n\n\
Respond with ONLY a single fenced ```json block matching this schema:\n\
{{\"investigations\": [ {{\"question\": string, \"property\": string, \"start_files\": [string], \
\"why_distinct\": string}} ]}}\n\
question: what the worker must find out. property: the security property under test. start_files: 1 to \
{MAX_START_FILES} existing repository-relative files where the worker starts. why_distinct: why the \
first pass may not already cover it. Ask defensive questions only; do not include payloads or exploit steps.",
        root = repo.display(),
    )
}

/// Validate a planner answer. `eligible` holds every repository-relative
/// file a worker may read.
pub fn parse_plan(
    text: &str,
    repo: &Path,
    eligible: &BTreeSet<String>,
    max_questions: usize,
) -> Result<Vec<Investigation>, PlanError> {
    let invalid = |reason: String| PlanError::Parse(format!("invalid refinement plan: {reason}"));
    let value = extract_json_value(text).ok_or_else(|| invalid("no JSON object".into()))?;
    let entries = value
        .get("investigations")
        .and_then(Value::as_array)
        .ok_or_else(|| invalid("missing \"investigations\" array".into()))?;
    if entries.len() > max_questions {
        return Err(invalid(format!(
            "{} investigations, more than the limit of {max_questions}",
            entries.len()
        )));
    }
    let mut seen = BTreeSet::new();
    let mut out = Vec::with_capacity(entries.len());
    for (index, entry) in entries.iter().enumerate() {
        let number = index + 1;
        let field = |name: &str, limit: usize| -> Result<String, PlanError> {
            let text = entry
                .get(name)
                .and_then(Value::as_str)
                .map(|text| text.split_whitespace().collect::<Vec<_>>().join(" "))
                .filter(|text| !text.is_empty())
                .ok_or_else(|| {
                    invalid(format!(
                        "investigation {number} has no non-empty \"{name}\""
                    ))
                })?;
            if text.chars().count() > limit {
                return Err(invalid(format!(
                    "investigation {number} \"{name}\" is longer than {limit} characters"
                )));
            }
            Ok(text)
        };
        let question = field("question", MAX_QUESTION_CHARS)?;
        let property = field("property", MAX_PROPERTY_CHARS)?;
        let why_distinct = field("why_distinct", MAX_WHY_CHARS)?;
        let files = entry
            .get("start_files")
            .and_then(Value::as_array)
            .filter(|files| (1..=MAX_START_FILES).contains(&files.len()))
            .ok_or_else(|| {
                invalid(format!(
                    "investigation {number} needs 1 to {MAX_START_FILES} \"start_files\""
                ))
            })?;
        let mut start_files = Vec::with_capacity(files.len());
        for file in files {
            let path = file
                .as_str()
                .map(|path| repo_relative(path, repo))
                .ok_or_else(|| invalid(format!("investigation {number} has a non-text file")))?;
            if !eligible.contains(&path) {
                return Err(invalid(format!(
                    "investigation {number} names {path:?}, which is not a readable file of the repository"
                )));
            }
            if !start_files.contains(&path) {
                start_files.push(path);
            }
        }
        if !seen.insert(question.to_lowercase()) {
            return Err(invalid(format!(
                "investigation {number} repeats an earlier question"
            )));
        }
        out.push(Investigation {
            property,
            question,
            start_files,
            why_distinct,
        });
    }
    Ok(out)
}

fn repo_relative(path: &str, repo: &Path) -> String {
    let path = path.trim();
    let relative = Path::new(path).strip_prefix(repo).map_or_else(
        |_| path.to_owned(),
        |rel| rel.to_string_lossy().into_owned(),
    );
    relative
        .trim_start_matches("./")
        .trim_start_matches('/')
        .replace('\\', "/")
}

const WORKER_PREAMBLE: &str = "\
You are a security investigator answering ONE targeted question about a larger codebase.
Start from the files named below. Follow callers, callees, routes, middleware and
configuration into any file of the repository with the read-only tools whenever the
question depends on them.

Report a finding only when the code supports a concrete root cause and the condition
that triggers it; do not report speculation.";

/// The prompt of one refinement worker.
#[must_use]
pub fn worker_prompt(
    repo: &Path,
    shard_id: &str,
    task: &str,
    investigation: &Investigation,
    reported: &[String],
) -> String {
    let mut files = String::new();
    for path in &investigation.start_files {
        // Writing to a String cannot fail.
        let _ = writeln!(files, "- {}", repo.join(path).display());
    }
    let mut reported_block = String::new();
    if !reported.is_empty() {
        reported_block.push_str("\nALREADY REPORTED in these files (file:lines CWE title confidence) - do not repeat these; a different weakness at the same place is new; report it:\n");
        for line in reported {
            let _ = writeln!(reported_block, "- {line}");
        }
    }
    format!(
        "{WORKER_PREAMBLE}\n\nSEVERITY RUBRIC:\n{SEVERITY_RUBRIC}\n\nREPOSITORY ROOT: {root}\nSHARD: {shard_id}\n\n\
TASK:\n{task}\n\n\
INVESTIGATION (candidate 1):\n{question}\n\
PROPERTY UNDER TEST: {property}\n\
START FILES (use the absolute paths given):\n{files}{reported_block}\n\
Respond with ONLY a single fenced ```json block matching this schema:\n\
{{\"findings\": [ {{\"id\": string, \"cwe\": string|null, \"file\": string, \
\"line_range\": [int,int]|null, \"severity\": \"P0\"|\"P1\"|\"P2\", \"confidence\": number, \
\"title\": string, \"root_cause\": string, \"exploit_preconditions\": string, \"evidence\": string}} ], \
\"dispositions\": [ {{\"candidate\": int, \"status\": \"investigated\"|\"unresolved\"}} ]}}\n\
If the investigation finds no supported vulnerability, set findings to an empty array.\n\
Report defensive source locations and concise code evidence only. Leave exploit_preconditions blank. \
Do not include payloads, exploit instructions or reproduction steps.\n\
Include exactly one disposition object, with \"candidate\": 1. Candidate 1 is this investigation; \
the start files and the already reported findings are not candidates.",
        root = repo.display(),
        question = investigation.question,
        property = investigation.property,
    )
}

/// The reuse key of a planner answer. A planner without settings of its own
/// keys on the Map model with a `null` reasoning effort, as the workers do.
#[must_use]
pub fn planner_key(
    prompt: &str,
    map_model: &str,
    planner_turns: usize,
    config: &RefineConfig,
) -> String {
    let identity = if config.own_planner() {
        json!([
            prompt,
            config.planner_model.as_deref().unwrap_or(map_model),
            config.planner_reasoning_effort,
            planner_turns,
            config.max_questions,
            config.planner_prices
        ])
    } else {
        json!([prompt, map_model, null, planner_turns, config.max_questions])
    };
    sha256_hex(identity.to_string().as_bytes())
}

/// The reuse key of a worker answer.
#[must_use]
pub fn worker_key(prompt: &str, map_model: &str, map_turns: usize) -> String {
    sha256_hex(
        json!([prompt, map_model, null, map_turns])
            .to_string()
            .as_bytes(),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn eligible() -> BTreeSet<String> {
        ["src/a.js", "src/b.js"]
            .into_iter()
            .map(String::from)
            .collect()
    }

    #[test]
    fn parse_plan_should_normalize_paths_and_whitespace() {
        let text = r#"{"investigations":[{"question":"  who  calls\nit ","property":"p","start_files":["/r/src/a.js","./src/a.js","src/b.js"],"why_distinct":"w"}]}"#;
        let plan = parse_plan(text, Path::new("/r"), &eligible(), 6).unwrap();
        assert_eq!(plan[0].question, "who calls it");
        assert_eq!(plan[0].start_files, vec!["src/a.js", "src/b.js"]);
    }

    #[test]
    fn parse_plan_should_reject_unknown_files_repeats_and_too_many() {
        let one = |q: &str, f: &str| {
            format!(
                r#"{{"question":"{q}","property":"p","start_files":["{f}"],"why_distinct":"w"}}"#
            )
        };
        let plan = |items: Vec<String>| format!(r#"{{"investigations":[{}]}}"#, items.join(","));
        let root = Path::new("/r");
        assert!(parse_plan(&plan(vec![one("q", "src/c.js")]), root, &eligible(), 6).is_err());
        assert!(
            parse_plan(
                &plan(vec![one("Q", "src/a.js"), one("q", "src/b.js")]),
                root,
                &eligible(),
                6
            )
            .is_err()
        );
        assert!(
            parse_plan(
                &plan(vec![one("a", "src/a.js"), one("b", "src/b.js")]),
                root,
                &eligible(),
                1
            )
            .is_err()
        );
        assert_eq!(
            parse_plan(r#"{"investigations":[]}"#, root, &eligible(), 1).unwrap(),
            vec![]
        );
    }

    #[test]
    fn prompt_without_ledger_should_differ_from_the_standard_prompt_only_in_the_ledger_text() {
        let root = Path::new("/r");
        let standard = planner_prompt("TASK TEXT", root, "LEDGER TEXT\n", 6);
        let expected = [
            (
                "The ledger below states what the first pass read and reported.",
                "No record of what the first pass read or reported is available.",
            ),
            ("LEDGER TEXT\n\n", ""),
            (
                "the first pass never read.",
                "the first pass may not have read.",
            ),
            (
                "Do not repeat work that the ledger shows as already investigated or reported. ",
                "",
            ),
            (
                "why the ledger does not already cover it.",
                "why the first pass may not already cover it.",
            ),
        ]
        .iter()
        .fold(standard, |text, (old, new)| {
            assert_eq!(text.matches(old).count(), 1, "{old}");
            text.replace(old, new)
        });
        let prompt = planner_prompt_without_ledger("TASK TEXT", root, 6);
        assert_eq!(prompt, expected);
        assert!(!prompt.to_lowercase().contains("ledger"));
    }

    #[test]
    fn refine_config_should_record_no_ledger_only_when_it_is_set() {
        let saved =
            r#"{"budget_usd":0.5,"max_questions":6,"preview":false,"prices":[0.07,0.005,0.22]}"#;
        let standard: RefineConfig = serde_json::from_str(saved).unwrap();
        assert!(!standard.no_ledger);
        assert_eq!(serde_json::to_string(&standard).unwrap(), saved);
        let without = RefineConfig {
            no_ledger: true,
            ..standard
        };
        assert_eq!(
            serde_json::to_string(&without).unwrap(),
            r#"{"budget_usd":0.5,"max_questions":6,"no_ledger":true,"preview":false,"prices":[0.07,0.005,0.22]}"#
        );
    }

    #[test]
    fn priced_should_count_cache_writes_as_input() {
        let cost = priced(
            [1.0, 0.5, 2.0],
            [1_000_000, 2_000_000, 1_000_000, 1_000_000],
        );
        assert!((cost - 5.0).abs() < 1e-12);
    }
}
