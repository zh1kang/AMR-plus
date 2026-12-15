//! Deterministic orderings, deduplications and identifiers of a finding set.

use std::cmp::Ordering;
use std::collections::BTreeSet;

use super::Finding;

/// Start-line distance within which [`dedup_anchored`] merges findings.
pub const ANCHOR_LINE_TOLERANCE: usize = 10;

/// Sort by file, line range, title and assignment.
pub fn sort_findings(findings: &mut [Finding]) {
    findings.sort_by(|a, b| {
        a.file
            .cmp(&b.file)
            .then(a.line_range.cmp(&b.line_range))
            .then(a.title.cmp(&b.title))
            .then(a.shard_id.cmp(&b.shard_id))
    });
}

/// Second-pass findings first, then first-pass ones; deduplicated and sorted.
#[must_use]
pub fn merge_stages(second: Vec<Finding>, mut first: Vec<Finding>) -> Vec<Finding> {
    let mut merged = second;
    merged.append(&mut first);
    let mut merged = dedup_findings(merged);
    sort_findings(&mut merged);
    merged
}

/// The key under which [`dedup_findings`] treats two findings as one: CWE,
/// file, start line in buckets of five, and the first 40 title characters,
/// all lowercased.
#[must_use]
pub fn dedup_key(finding: &Finding) -> String {
    let title: String = finding.title.to_lowercase().chars().take(40).collect();
    let bucket = finding.line_range.map_or(0, |(start, _)| start / 5);
    format!(
        "{}|{}|{}|{}",
        finding.cwe.as_deref().unwrap_or("").to_lowercase(),
        finding.file.to_lowercase(),
        bucket,
        title
    )
}

/// Keep the first finding of each [`dedup_key`], in input order.
#[must_use]
pub fn dedup_findings(findings: Vec<Finding>) -> Vec<Finding> {
    let mut seen = BTreeSet::new();
    findings
        .into_iter()
        .filter(|finding| seen.insert(dedup_key(finding)))
        .collect()
}

/// Give each finding with an empty id the id `f-NNNN` of its position.
pub fn assign_ids(findings: &mut [Finding]) {
    for (index, finding) in findings.iter_mut().enumerate() {
        if finding.id.trim().is_empty() {
            finding.id = format!("f-{index:04}");
        }
    }
}

/// Most severe first, then by confidence, file and id.
pub fn prioritize(findings: &mut [Finding]) {
    findings.sort_by(|a, b| {
        b.severity
            .rank()
            .cmp(&a.severity.rank())
            .then(
                b.confidence
                    .partial_cmp(&a.confidence)
                    .unwrap_or(Ordering::Equal),
            )
            .then(a.file.cmp(&b.file))
            .then(a.id.cmp(&b.id))
    });
}

/// The deterministic reducer. Findings are visited by file (lowercase), CWE
/// (trimmed, lowercase), start line, end line (a missing line counts as 0)
/// and title. A finding merges into the first earlier anchor with the same
/// file and CWE whose start line is within [`ANCHOR_LINE_TOLERANCE`]; a
/// finding without a CWE also needs the anchor's title prefix, and two
/// findings without lines merge only on equal title prefixes. This is the
/// rule of the offline analysis, so its numbers can be reproduced.
#[must_use]
pub fn dedup_anchored(mut findings: Vec<Finding>) -> Vec<Finding> {
    let cwe = |finding: &Finding| finding.cwe.as_deref().unwrap_or("").trim().to_lowercase();
    let title = |finding: &Finding| -> String {
        finding
            .title
            .trim()
            .to_lowercase()
            .chars()
            .take(40)
            .collect()
    };
    let start = |finding: &Finding| finding.line_range.map(|(start, _)| start);
    let sort_key = |finding: &Finding| {
        let (first, last) = finding.line_range.unwrap_or((0, 0));
        (
            finding.file.to_lowercase(),
            cwe(finding),
            first,
            last,
            finding.title.clone(),
        )
    };
    findings.sort_by_cached_key(sort_key);

    let mut anchors: Vec<Finding> = Vec::with_capacity(findings.len());
    for finding in findings {
        let (file, class, prefix, line) = (
            finding.file.to_lowercase(),
            cwe(&finding),
            title(&finding),
            start(&finding),
        );
        let duplicate = anchors.iter().any(|anchor| {
            if anchor.file.to_lowercase() != file || cwe(anchor) != class {
                return false;
            }
            if class.is_empty() && title(anchor) != prefix {
                return false;
            }
            match (start(anchor), line) {
                (Some(anchor_line), Some(line)) => {
                    anchor_line.abs_diff(line) <= ANCHOR_LINE_TOLERANCE
                }
                (None, None) => title(anchor) == prefix,
                _ => false,
            }
        });
        if !duplicate {
            anchors.push(finding);
        }
    }
    anchors
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::finding::Severity;
    use proptest::prelude::*;

    fn finding(file: &str, cwe: Option<&str>, line: Option<usize>, title: &str) -> Finding {
        Finding {
            id: String::new(),
            cwe: cwe.map(Into::into),
            file: file.into(),
            line_range: line.map(|line| (line, line)),
            severity: Severity::P1,
            confidence: 0.5,
            title: title.into(),
            root_cause: String::new(),
            exploit_preconditions: String::new(),
            evidence: String::new(),
            selector_id: None,
            shard_id: None,
        }
    }

    #[test]
    fn dedup_anchored_should_merge_same_class_within_tolerance() {
        let kept = dedup_anchored(vec![
            finding("a.js", Some("CWE-89"), Some(20), "second"),
            finding("A.js", Some("cwe-89 "), Some(12), "first"),
            finding("a.js", Some("CWE-79"), Some(12), "other class"),
            finding("a.js", Some("CWE-89"), Some(33), "far"),
        ]);
        let titles: Vec<_> = kept.iter().map(|f| f.title.as_str()).collect();
        assert_eq!(titles, vec!["other class", "first", "far"]);
    }

    #[test]
    fn dedup_anchored_should_need_equal_titles_without_a_cwe() {
        let kept = dedup_anchored(vec![
            finding("a.js", None, Some(10), "Open redirect"),
            finding("a.js", None, Some(11), "open redirect "),
            finding("a.js", None, Some(12), "Other"),
            finding("a.js", None, None, "x"),
            finding("a.js", None, None, "X"),
        ]);
        assert_eq!(kept.len(), 3);
    }

    #[test]
    fn assign_ids_should_fill_only_empty_ids() {
        let mut findings = vec![finding("a", None, None, "t"), finding("b", None, None, "t")];
        findings[1].id = "keep".into();
        assign_ids(&mut findings);
        assert_eq!(findings[0].id, "f-0000");
        assert_eq!(findings[1].id, "keep");
    }

    fn arb_findings() -> impl Strategy<Value = Vec<Finding>> {
        let item = (
            prop::sample::select(vec!["a.js", "A.js", "b.py"]),
            prop::option::of(prop::sample::select(vec!["CWE-89", "cwe-89", "CWE-79", ""])),
            prop::option::of(1usize..60),
            prop::sample::select(vec!["SQL injection", "sql injection", "XSS", "Other"]),
        );
        prop::collection::vec(item, 0..40).prop_map(|items| {
            items
                .into_iter()
                .map(|(file, cwe, line, title)| finding(file, cwe, line, title))
                .collect()
        })
    }

    fn is_subsequence(small: &[Finding], large: &[Finding]) -> bool {
        let mut rest = large.iter();
        small.iter().all(|item| rest.any(|other| other == item))
    }

    proptest! {
        #[test]
        fn dedup_findings_should_be_idempotent_and_keyed(findings in arb_findings()) {
            let once = dedup_findings(findings.clone());
            prop_assert_eq!(dedup_findings(once.clone()), once.clone());
            prop_assert!(is_subsequence(&once, &findings));
            let keys: BTreeSet<_> = once.iter().map(dedup_key).collect();
            prop_assert_eq!(keys.len(), once.len());
        }

        #[test]
        fn dedup_anchored_should_be_idempotent(findings in arb_findings()) {
            let once = dedup_anchored(findings.clone());
            prop_assert_eq!(dedup_anchored(once.clone()), once.clone());
            prop_assert!(once.len() <= findings.len());
            for kept in &once {
                prop_assert!(findings.contains(kept));
            }
        }
    }
}
