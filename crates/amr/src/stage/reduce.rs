//! The pure part of Reduce: overlap groups, the reducer prompt, and the
//! parsed decision of one group.

use std::collections::{BTreeMap, BTreeSet};

use futures::StreamExt;
use serde_json::Value;

use crate::answer::extract_json_value;
use crate::artifact::ArtifactStore;
use crate::artifact::record::{
    RecordStatus, Verdict, WorkerFailure, WorkerOutcome, WorkerRecord, WorkerResult,
};
use crate::artifact::report::Spend;
use crate::error::ScanError;
use crate::finding::order::dedup_anchored;
use crate::finding::{Finding, Severity};
use crate::scan::parent::ParentRun;
use crate::worker::Worker;
use crate::worker::run::WorkerProfile;

/// Protocol of the agent reducer. A resumed scan reuses reducer records only
/// from a parent with the same protocol.
pub const REDUCE_PROTOCOL: u32 = 2;
/// Protocol of the dedup-only reducer.
pub const DEDUP_ONLY_PROTOCOL: u32 = 3;
/// Protocol of the deterministic reducer.
pub const DETERMINISTIC_PROTOCOL: u32 = 4;

/// Size at which a group closes at the next gap. A run of overlapping
/// findings is never split, however large.
const GROUP_TARGET_BYTES: usize = 12_000;
/// A finding that starts within this many lines after the end of an earlier
/// finding of its group, in the same file, stays in that group.
pub const OVERLAP_LINES: usize = 20;

/// The reducer variant.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Reducer {
    /// An agent groups duplicates and rejects unsupported findings.
    Agent,
    /// An agent rejects only named duplicates.
    DedupOnly,
    /// [`crate::finding::order::dedup_anchored`], with no model call.
    Deterministic,
}

impl Reducer {
    /// The protocol recorded in `config.json`.
    #[must_use]
    pub fn protocol(self) -> u32 {
        match self {
            Self::Agent => REDUCE_PROTOCOL,
            Self::DedupOnly => DEDUP_ONLY_PROTOCOL,
            Self::Deterministic => DETERMINISTIC_PROTOCOL,
        }
    }
}

/// Split findings (sorted by file and line) into groups of one file each. A
/// group closes at a new file, or at a gap of more than [`OVERLAP_LINES`]
/// after every earlier finding once the group holds [`GROUP_TARGET_BYTES`].
#[must_use]
pub fn overlap_groups(findings: &[Finding]) -> Vec<&[Finding]> {
    let mut groups = Vec::new();
    let mut start = 0;
    let mut bytes = 0;
    let mut reach = 0;
    for (index, finding) in findings.iter().enumerate() {
        let size = serde_json::to_vec(finding).map_or(0, |json| json.len());
        if index > start {
            let new_file = findings[index - 1].file != finding.file;
            let gap = finding
                .line_range
                .is_some_and(|(begin, _)| begin > reach + OVERLAP_LINES);
            if new_file || (gap && bytes >= GROUP_TARGET_BYTES) {
                groups.push(&findings[start..index]);
                start = index;
                bytes = 0;
                reach = 0;
            }
        }
        bytes += size;
        reach = reach.max(finding.line_range.map_or(0, |(_, end)| end));
    }
    if start < findings.len() {
        groups.push(&findings[start..]);
    }
    groups
}

/// The reducer prompt for one group.
#[must_use]
pub fn reduce_prompt(preamble: &str, group: &[Finding], dedup_only: bool) -> String {
    // Findings hold only strings, numbers and lists: serialization cannot fail.
    let findings = serde_json::to_string(group).unwrap_or_default();
    let rule = if dedup_only {
        "Group findings only when they describe the same root cause through the same mechanism. \
Findings on the same or overlapping lines with a different mechanism are different findings: accept each of them. \
From each group accept exactly one finding, the one with the most precise location and evidence, and reject the others with the reason \"duplicate of <ID>\", where <ID> is the accepted finding. \
Do not reject a finding for any other reason, including weak or missing evidence."
    } else {
        "Group findings that describe the same root cause at the same or overlapping source location. \
From each group accept exactly one finding, the one with the most precise location and evidence, and reject the others with the reason \"duplicate of <ID>\". \
Reject findings whose source evidence does not support them, and reconcile findings that conflict."
    };
    format!(
        "{preamble}\n\
These findings come from independent workers that each examined part of the repository, so several may describe the same issue. \
{rule} \
Retain IDs without rewriting the evidence. Do not describe exploit steps, preconditions, payloads or chains.\n\
Respond with JSON containing an \"accepted\" array of IDs, a \"rejections\" object mapping every other ID to a short reason, \
and a \"priorities\" object mapping each accepted ID to \"P0\", \"P1\" or \"P2\". Account for each ID exactly once.\n\
Input findings: {findings}"
    )
}

/// A reducer's decision on one group.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Decision {
    accepted: BTreeSet<String>,
    priorities: BTreeMap<String, Severity>,
}

impl Decision {
    /// Parse a decision that accounts for every finding of `group` exactly
    /// once: accepted, or rejected with a non-empty reason. Unknown IDs or
    /// levels among the optional priorities are ignored.
    ///
    /// With `dedup_only`, a rejection stands only when its reason names an
    /// accepted finding as the kept duplicate; any other rejection is undone.
    #[must_use]
    pub fn parse(text: &str, group: &[Finding], dedup_only: bool) -> Option<Self> {
        let value = extract_json_value(text)?;
        let accepted_ids = value.get("accepted")?.as_array()?;
        let rejected = value.get("rejections")?.as_object()?;
        let mut accepted: BTreeSet<String> = accepted_ids
            .iter()
            .map(|id| id.as_str().map(str::to_owned))
            .collect::<Option<_>>()?;
        let accounted = accepted.len() == accepted_ids.len()
            && accepted.len() + rejected.len() == group.len()
            && group.iter().all(|finding| {
                accepted.contains(&finding.id)
                    ^ rejected
                        .get(&finding.id)
                        .and_then(Value::as_str)
                        .is_some_and(|reason| !reason.trim().is_empty())
            });
        if !accounted {
            return None;
        }
        if dedup_only {
            let kept = accepted.clone();
            for (id, reason) in rejected {
                if !names_kept_duplicate(reason.as_str().unwrap_or_default(), id, &kept) {
                    accepted.insert(id.clone());
                }
            }
        }
        let priorities = value
            .get("priorities")
            .and_then(Value::as_object)
            .into_iter()
            .flatten()
            .filter(|(id, _)| accepted.contains(*id))
            .filter_map(|(id, level)| Some((id.clone(), level.as_str()?.parse().ok()?)))
            .collect();
        Some(Self {
            accepted,
            priorities,
        })
    }

    /// The accepted findings of `group`, in group order, with the reducer's
    /// priorities.
    pub fn apply<'a>(&'a self, group: &'a [Finding]) -> impl Iterator<Item = Finding> + 'a {
        group
            .iter()
            .filter(|finding| self.accepted.contains(&finding.id))
            .map(|finding| {
                let mut finding = finding.clone();
                if let Some(severity) = self.priorities.get(&finding.id) {
                    finding.severity = *severity;
                }
                finding
            })
    }
}

/// Whether `reason` starts with "duplicate of <ID>" for an accepted finding
/// other than the rejected one. Words after the ID are allowed.
fn names_kept_duplicate(reason: &str, rejected: &str, accepted: &BTreeSet<String>) -> bool {
    const PREFIX: &str = "duplicate of";
    let reason = reason.trim();
    if !reason
        .get(..PREFIX.len())
        .is_some_and(|head| head.eq_ignore_ascii_case(PREFIX))
    {
        return false;
    }
    let Some(named) = reason[PREFIX.len()..].split_whitespace().next() else {
        return false;
    };
    let named = named.trim_matches(|c: char| !(c.is_alphanumeric() || matches!(c, '-' | '_')));
    named != rejected && accepted.contains(named)
}

/// Settings of the Reduce stage.
pub struct ReduceInput<'a> {
    /// The reducer.
    pub reducer: Reducer,
    /// The opening of every reducer prompt.
    pub preamble: &'a str,
    /// Reduce model.
    pub model: &'a str,
    /// Reduce turns.
    pub turns: usize,
    /// Workers in flight.
    pub concurrency: usize,
    /// A parent whose reducer ran on the same findings with this reducer.
    pub reuse_from: Option<&'a ParentRun>,
}

/// What Reduce produced.
#[derive(Debug, Default)]
pub struct Reduction {
    /// Accepted findings, and every finding of a group without a decision.
    pub findings: Vec<Finding>,
    /// Groups without a decision.
    pub fallback_groups: usize,
    /// Findings in those groups.
    pub fallback_findings: usize,
    /// What the reducers of this attempt cost.
    pub spend: Spend,
}

/// Reduce `findings` (deduplicated, sorted by file and line): one worker per
/// overlap group, each recorded as `reduce-NNNN.json`.
pub async fn run_reduce(
    worker: &dyn Worker,
    store: &ArtifactStore,
    input: &ReduceInput<'_>,
    findings: &[Finding],
) -> Result<Reduction, ScanError> {
    if input.reducer == Reducer::Deterministic {
        return Ok(Reduction {
            findings: dedup_anchored(findings.to_vec()),
            ..Reduction::default()
        });
    }
    let dedup_only = input.reducer == Reducer::DedupOnly;
    let jobs = overlap_groups(findings)
        .into_iter()
        .enumerate()
        .map(|(index, group)| async move {
            let name = format!("reduce-{index:04}");
            let reused = match input.reuse_from {
                Some(parent) => parent.completed(&name)?.map(|run| (run, parent)),
                None => None,
            };
            let (result, reused_from): (WorkerResult, _) = if let Some((run, parent)) = reused {
                (Ok(run), Some(parent.dir().to_path_buf()))
            } else {
                let profile = WorkerProfile::reduce(input.model, input.turns);
                let prompt = reduce_prompt(input.preamble, group, dedup_only);
                let result = worker.run(&prompt, profile).await;
                (result.map_err(WorkerFailure::Run), None)
            };
            Ok::<_, ScanError>((name, group, result, reused_from))
        });
    let mut done = futures::stream::iter(jobs).buffered(input.concurrency.max(1));
    let mut reduction = Reduction::default();
    while let Some(job) = done.next().await {
        let (name, group, result, reused_from) = job?;
        if reused_from.is_none() {
            reduction.spend.add(&result);
        }
        let decision = result
            .as_ref()
            .ok()
            .and_then(|run| Decision::parse(&run.text, group, dedup_only));
        let mut verdict = match (&decision, &result) {
            (Some(_), _) => Verdict::new(RecordStatus::Complete, WorkerOutcome::Accepted),
            (None, Ok(_)) => Verdict::new(RecordStatus::Incomplete, WorkerOutcome::InvalidOutput),
            (None, Err(failure)) => Verdict::new(RecordStatus::Incomplete, failure.outcome()),
        };
        verdict.reused_from = reused_from;
        store.write_json(
            &format!("{name}.json"),
            &WorkerRecord::new(&result, &verdict),
        )?;
        if let Some(decision) = decision {
            reduction.findings.extend(decision.apply(group));
        } else {
            reduction.findings.extend_from_slice(group);
            reduction.fallback_groups += 1;
            reduction.fallback_findings += group.len();
        }
    }
    Ok(reduction)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn finding(id: &str, file: &str, start: usize, end: usize) -> Finding {
        Finding {
            id: id.into(),
            cwe: None,
            file: file.into(),
            line_range: Some((start, end)),
            severity: Severity::P2,
            confidence: 0.5,
            title: "t".into(),
            root_cause: String::new(),
            exploit_preconditions: String::new(),
            evidence: "e".repeat(3_000),
            selector_id: None,
            shard_id: None,
        }
    }

    #[test]
    fn overlap_groups_should_split_at_files_and_at_gaps_past_the_target() {
        let findings = vec![
            finding("1", "a", 1, 2),
            finding("2", "a", 10, 12),
            finding("3", "a", 20, 30),
            finding("4", "a", 40, 41),
            finding("5", "a", 100, 101),
            finding("6", "b", 1, 1),
        ];
        let sizes: Vec<_> = overlap_groups(&findings).iter().map(|g| g.len()).collect();
        assert_eq!(sizes, vec![4, 1, 1]);
        let small: Vec<_> = findings[..5]
            .iter()
            .cloned()
            .map(|mut f| {
                f.evidence.clear();
                f
            })
            .collect();
        assert_eq!(overlap_groups(&small).len(), 1);
    }

    #[test]
    fn decision_should_require_every_id_exactly_once() {
        let group = vec![finding("a", "f", 1, 1), finding("b", "f", 2, 2)];
        let ok = r#"{"accepted":["a"],"rejections":{"b":"duplicate of a"},"priorities":{"a":"P0","b":"P0"}}"#;
        let decision = Decision::parse(ok, &group, false).unwrap();
        let kept: Vec<_> = decision.apply(&group).collect();
        assert_eq!(kept.len(), 1);
        assert_eq!(kept[0].severity, Severity::P0);
        let missing = r#"{"accepted":["a"],"rejections":{}}"#;
        assert_eq!(Decision::parse(missing, &group, false), None);
        let both = r#"{"accepted":["a","b"],"rejections":{"b":"x"}}"#;
        assert_eq!(Decision::parse(both, &group, false), None);
    }

    #[test]
    fn dedup_only_should_undo_rejections_that_name_no_kept_duplicate() {
        let group = vec![
            finding("a", "f", 1, 1),
            finding("b", "f", 2, 2),
            finding("c", "f", 3, 3),
        ];
        let text = r#"{"accepted":["a"],"rejections":{"b":"Duplicate of a.","c":"weak evidence"}}"#;
        let decision = Decision::parse(text, &group, true).unwrap();
        let ids: Vec<_> = decision.apply(&group).map(|f| f.id).collect();
        assert_eq!(ids, vec!["a", "c"]);
    }
}
