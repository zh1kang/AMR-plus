//! Judging one worker answer: which findings to keep, and the verdict that
//! decides whether a resumed scan reuses the answer.

use std::collections::BTreeSet;
use std::io::BufRead;
use std::path::{Component, MAIN_SEPARATOR, Path};

use serde_json::Value;

use super::{Finding, parse_findings};
use crate::answer::extract_json_value;
use crate::artifact::record::{RecordStatus, Verdict, WorkerOutcome, WorkerResult, run_of};

/// How an answer accounted for its numbered candidates.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Dispositions {
    /// Every candidate was investigated.
    Resolved,
    /// These one-based candidates were not investigated.
    Unresolved(Vec<usize>),
    /// An entry named an unknown or repeated candidate, or had no number.
    Malformed,
}

/// Check the `dispositions` array of `text` against `expected` candidates.
/// With `ignore_unknown`, an entry outside `1..=expected` is skipped instead
/// of making the answer malformed: second-pass workers have one candidate
/// and number their hypotheses as further entries.
#[must_use]
pub fn check_dispositions(text: &str, expected: usize, ignore_unknown: bool) -> Dispositions {
    let all = || Dispositions::Unresolved((1..=expected).collect());
    let Some(value) = extract_json_value(text) else {
        return all();
    };
    let Some(entries) = value.get("dispositions").and_then(Value::as_array) else {
        return all();
    };
    let candidates = 1..=expected;
    let mut seen = BTreeSet::new();
    let mut investigated = BTreeSet::new();
    for entry in entries {
        let Some(number) = entry
            .get("candidate")
            .and_then(Value::as_u64)
            .and_then(|number| usize::try_from(number).ok())
        else {
            return Dispositions::Malformed;
        };
        if ignore_unknown && !candidates.contains(&number) {
            continue;
        }
        if !candidates.contains(&number) || !seen.insert(number) {
            return Dispositions::Malformed;
        }
        if entry.get("status").and_then(Value::as_str) == Some("investigated") {
            investigated.insert(number);
        }
    }
    let missing: Vec<usize> = candidates
        .filter(|number| !investigated.contains(number))
        .collect();
    if missing.is_empty() {
        Dispositions::Resolved
    } else {
        Dispositions::Unresolved(missing)
    }
}

/// Make `finding.file` a `/`-separated path relative to `repo` (canonical)
/// and check that it names a visible regular file in the repository whose
/// line range exists. Returns false for a finding to drop.
#[must_use]
pub fn normalize_finding(finding: &mut Finding, repo: &Path) -> bool {
    let file = Path::new(&finding.file);
    let relative = if file.is_absolute() {
        match file.strip_prefix(repo) {
            Ok(path) => path,
            Err(_) => return false,
        }
    } else {
        file
    };
    let hidden_or_escaping = relative.components().any(|part| match part {
        Component::CurDir => false,
        Component::Normal(name) => name.to_string_lossy().starts_with('.'),
        _ => true,
    });
    if hidden_or_escaping {
        return false;
    }
    let Ok(path) = repo.join(relative).canonicalize() else {
        return false;
    };
    let Some(relative) = path.strip_prefix(repo).ok().and_then(Path::to_str) else {
        return false;
    };
    if !path.is_file()
        || relative
            .split(MAIN_SEPARATOR)
            .any(|part| part.starts_with('.'))
    {
        return false;
    }
    if let Some((start, end)) = finding.line_range
        && (start == 0 || end < start || !line_exists(&path, end))
    {
        return false;
    }
    finding.file = relative.replace(MAIN_SEPARATOR, "/");
    true
}

fn line_exists(path: &Path, line: usize) -> bool {
    let Ok(file) = std::fs::File::open(path) else {
        return false;
    };
    std::io::BufReader::new(file)
        .lines()
        .nth(line - 1)
        .is_some_and(|line| line.is_ok())
}

/// Judge one worker answer for an assignment of `expected` candidates.
///
/// Findings with an invalid location are dropped and counted. Valid
/// findings are kept even when the verdict is incomplete, so a partial answer
/// still reaches the reducer.
#[must_use]
pub fn judge(
    result: &WorkerResult,
    expected: usize,
    assignment_id: &str,
    repo: &Path,
    ignore_unknown: bool,
) -> (Vec<Finding>, Verdict) {
    let unresolved = |outcome| Verdict {
        unresolved_candidates: (1..=expected).collect(),
        ..Verdict::new(RecordStatus::Incomplete, outcome)
    };
    let run = match result {
        Ok(run) => run,
        Err(failure) => return (Vec::new(), unresolved(failure.outcome())),
    };
    let Some(parsed) = parse_findings(&run.text) else {
        return (Vec::new(), unresolved(WorkerOutcome::InvalidOutput));
    };
    let mut invalid_findings = 0;
    let mut findings = Vec::with_capacity(parsed.len());
    for mut finding in parsed {
        finding.exploit_preconditions.clear();
        finding.shard_id = Some(assignment_id.to_owned());
        if normalize_finding(&mut finding, repo) {
            findings.push(finding);
        } else {
            invalid_findings += 1;
        }
    }
    let mut verdict = match check_dispositions(&run.text, expected, ignore_unknown) {
        Dispositions::Malformed => {
            Verdict::new(RecordStatus::Incomplete, WorkerOutcome::InvalidOutput)
        }
        Dispositions::Unresolved(missing) => Verdict {
            unresolved_candidates: missing,
            ..Verdict::new(
                RecordStatus::Incomplete,
                WorkerOutcome::UnresolvedCandidates,
            )
        },
        Dispositions::Resolved if invalid_findings > 0 => {
            Verdict::new(RecordStatus::Incomplete, WorkerOutcome::InvalidLocation)
        }
        Dispositions::Resolved => Verdict::new(RecordStatus::Complete, WorkerOutcome::Accepted),
    };
    verdict.invalid_findings = invalid_findings;
    (findings, verdict)
}

/// Repository-relative paths that a worker read without a read error. A
/// path is resolved through symbolic links so two spellings count once.
pub fn read_paths<'a>(
    result: &'a WorkerResult,
    repo: &'a Path,
) -> impl Iterator<Item = String> + 'a {
    run_of(result)
        .into_iter()
        .flat_map(|run| &run.reads)
        .filter(|read| !read.error)
        .map(move |read| {
            repo.join(&read.path)
                .canonicalize()
                .ok()
                .and_then(|path| {
                    path.strip_prefix(repo)
                        .ok()
                        .map(|rel| rel.to_string_lossy().into_owned())
                })
                .unwrap_or_else(|| relativize(&read.path, repo))
        })
}

/// `file` relative to `repo` when it is under it, else unchanged.
#[must_use]
pub fn relativize(file: &str, repo: &Path) -> String {
    match Path::new(file).strip_prefix(repo) {
        Ok(rel) => rel.to_string_lossy().into_owned(),
        Err(_) => file.to_owned(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::artifact::record::WorkerRun;

    fn repo() -> (tempfile::TempDir, std::path::PathBuf) {
        let dir = tempfile::tempdir().unwrap();
        std::fs::create_dir_all(dir.path().join("src")).unwrap();
        std::fs::write(dir.path().join("src/a.js"), "one\ntwo\nthree\n").unwrap();
        std::fs::write(dir.path().join(".env"), "x\n").unwrap();
        let root = dir.path().canonicalize().unwrap();
        (dir, root)
    }

    fn finding(file: &str, range: Option<(usize, usize)>) -> Finding {
        Finding {
            id: String::new(),
            cwe: None,
            file: file.into(),
            line_range: range,
            severity: super::super::Severity::P1,
            confidence: 0.5,
            title: "t".into(),
            root_cause: String::new(),
            exploit_preconditions: "steps".into(),
            evidence: String::new(),
            selector_id: None,
            shard_id: None,
        }
    }

    #[test]
    fn normalize_should_accept_absolute_and_dotted_paths_inside_the_repo() {
        let (_dir, root) = repo();
        let mut absolute = finding(&root.join("src/a.js").to_string_lossy(), Some((1, 3)));
        assert!(normalize_finding(&mut absolute, &root));
        assert_eq!(absolute.file, "src/a.js");
        let mut dotted = finding("./src/a.js", None);
        assert!(normalize_finding(&mut dotted, &root));
        assert_eq!(dotted.file, "src/a.js");
    }

    #[test]
    fn normalize_should_reject_hidden_escaping_missing_and_out_of_range() {
        let (_dir, root) = repo();
        for (file, range) in [
            (".env", None),
            ("../x", None),
            ("src/missing.js", None),
            ("src/a.js", Some((0, 1))),
            ("src/a.js", Some((3, 2))),
            ("src/a.js", Some((1, 4))),
            ("/etc/passwd", None),
        ] {
            assert!(
                !normalize_finding(&mut finding(file, range), &root),
                "{file}"
            );
        }
    }

    #[test]
    fn dispositions_should_be_malformed_on_a_repeated_or_unknown_candidate() {
        let repeated = r#"{"dispositions":[{"candidate":1,"status":"investigated"},{"candidate":1,"status":"investigated"}]}"#;
        assert_eq!(
            check_dispositions(repeated, 2, false),
            Dispositions::Malformed
        );
        let unknown = r#"{"dispositions":[{"candidate":3,"status":"investigated"}]}"#;
        assert_eq!(
            check_dispositions(unknown, 2, false),
            Dispositions::Malformed
        );
        assert_eq!(
            check_dispositions(unknown, 2, true),
            Dispositions::Unresolved(vec![1, 2])
        );
    }

    #[test]
    fn dispositions_should_list_candidates_not_investigated() {
        let text = r#"{"dispositions":[{"candidate":2,"status":"investigated"},{"candidate":1,"status":"unresolved"}]}"#;
        assert_eq!(
            check_dispositions(text, 3, false),
            Dispositions::Unresolved(vec![1, 3])
        );
        assert_eq!(
            check_dispositions("prose", 2, false),
            Dispositions::Unresolved(vec![1, 2])
        );
    }

    #[test]
    fn judge_should_drop_invalid_locations_and_mark_the_verdict() {
        let (_dir, root) = repo();
        let text = r#"{"findings":[{"file":"src/a.js","line_range":[1,2],"severity":"P1","title":"t","exploit_preconditions":"x"},{"file":".env","severity":"P1","title":"t"}],"dispositions":[{"candidate":1,"status":"investigated"}]}"#;
        let result = Ok(WorkerRun {
            text: text.into(),
            ..WorkerRun::default()
        });
        let (findings, verdict) = judge(&result, 1, "shard-0003", &root, false);
        assert_eq!(findings.len(), 1);
        assert_eq!(findings[0].shard_id.as_deref(), Some("shard-0003"));
        assert!(findings[0].exploit_preconditions.is_empty());
        assert_eq!(verdict.outcome, WorkerOutcome::InvalidLocation);
        assert_eq!(verdict.invalid_findings, 1);
        assert_eq!(verdict.status, RecordStatus::Incomplete);
    }

    #[test]
    fn judge_should_accept_a_resolved_answer() {
        let (_dir, root) = repo();
        let text = r#"```json
{"findings":[],"dispositions":[{"candidate":1,"status":"investigated"}]}
```"#;
        let result = Ok(WorkerRun {
            text: text.into(),
            ..WorkerRun::default()
        });
        let (findings, verdict) = judge(&result, 1, "shard-0000", &root, false);
        assert!(findings.is_empty());
        assert_eq!(
            verdict,
            Verdict::new(RecordStatus::Complete, WorkerOutcome::Accepted)
        );
    }
}
