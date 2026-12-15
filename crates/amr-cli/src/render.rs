//! The Markdown form of a scan report.

use std::fmt::Write as _;

use amr::artifact::report::ScanReport;
use amr::finding::{Finding, Severity};
use serde::Serialize;

/// The snake-case word of a status enum.
fn word(value: &impl Serialize) -> String {
    serde_json::to_value(value)
        .ok()
        .and_then(|value| value.as_str().map(str::to_owned))
        .unwrap_or_default()
}

fn count(findings: &[Finding], severity: Severity) -> usize {
    findings
        .iter()
        .filter(|finding| finding.severity == severity)
        .count()
}

/// A Markdown summary of `report`: a metrics table, then every finding.
pub fn markdown(report: &ScanReport) -> String {
    let mut md = String::new();
    // Writing to a `String` cannot fail.
    let _ = write_markdown(&mut md, report);
    md
}

fn write_markdown(md: &mut String, report: &ScanReport) -> std::fmt::Result {
    writeln!(md, "# Security scan: {} findings\n", report.findings.len())?;
    writeln!(
        md,
        "Profile `{}` over `{}`.\n",
        report.profile, report.repo_root
    )?;
    writeln!(md, "| Metric | Value |\n|---|---|")?;
    writeln!(
        md,
        "| Files scanned (had signals) | {} |",
        report.scanned_files
    )?;
    writeln!(
        md,
        "| Files dropped (no signals) | {} |",
        report.dropped_files
    )?;
    writeln!(md, "| Signals | {} |", report.signals)?;
    writeln!(md, "| Shards (map workers) | {} |", report.shards)?;
    if report.worker_failures > 0 {
        writeln!(
            md,
            "| Workers failed (coverage gap) | {} |",
            report.worker_failures
        )?;
    }
    writeln!(
        md,
        "| P0 / P1 / P2 | {} / {} / {} |",
        count(&report.findings, Severity::P0),
        count(&report.findings, Severity::P1),
        count(&report.findings, Severity::P2)
    )?;
    if let Some(execution) = &report.execution {
        let coverage = &execution.coverage;
        writeln!(md, "| Completion | {} |", word(&execution.status))?;
        writeln!(md, "| Reduce | {} |", word(&execution.reducer))?;
        writeln!(
            md,
            "| Files eligible / in selector scope / with signals | {} / {} / {} |",
            coverage.eligible_files, coverage.in_scope_files, coverage.signal_files
        )?;
        writeln!(
            md,
            "| Shards queued / dispatched / unresolved | {} / {} / {} |",
            coverage.queued_shards, coverage.dispatched_shards, coverage.unresolved_shards
        )?;
        writeln!(
            md,
            "| Files read / reducer groups kept unreviewed | {} / {} |",
            coverage.files_read, coverage.reducer_fallback_groups
        )?;
        match execution.estimated_cost_usd {
            Some(cost) => writeln!(md, "| Estimated cost | ${cost:.4} |")?,
            None => writeln!(md, "| Estimated cost | Unknown |")?,
        }
    }
    writeln!(
        md,
        "| Tokens (in/out) | {} / {} |",
        report.tokens.input, report.tokens.output
    )?;
    writeln!(md, "| Duration | {} ms |\n", report.duration_ms)?;

    writeln!(md, "## Findings\n")?;
    if report.findings.is_empty() {
        writeln!(md, "_No findings._")?;
    }
    for finding in &report.findings {
        let location = match finding.line_range {
            Some((start, end)) if start == end => format!("{}:{start}", finding.file),
            Some((start, end)) => format!("{}:{start}-{end}", finding.file),
            None => finding.file.clone(),
        };
        let cwe = finding
            .cwe
            .as_deref()
            .map(|cwe| format!(" ({cwe})"))
            .unwrap_or_default();
        writeln!(md, "### [{:?}] {}{cwe}\n", finding.severity, finding.title)?;
        writeln!(md, "- **Location:** `{location}`")?;
        writeln!(md, "- **Confidence:** {:.2}", finding.confidence)?;
        for (label, text) in [
            ("Root cause", &finding.root_cause),
            ("Preconditions", &finding.exploit_preconditions),
            ("Evidence", &finding.evidence),
        ] {
            if !text.is_empty() {
                writeln!(md, "- **{label}:** {text}")?;
            }
        }
        writeln!(md)?;
    }
    Ok(())
}
