//! The `amr` command: an audited Agentic `MapReduce` security scan.

mod harness;
mod render;

use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::sync::Arc;

use amr::artifact::pretty_json;
use amr::artifact::report::ScanReport;
use amr::finding::Severity;
use amr::provider::governed::{Governed, RunSettings};
use amr::provider::openai::OpenAiChat;
use amr::provider::pricing::is_standard_openai;
use amr::scan::config::ScanArgs;
use amr::scan::run::run_scan;
use amr::stage::plan::MAX_TASK_BYTES;
use amr::stage::reduce::Reducer;
use amr::stage::refine::{DEFAULT_MAX_QUESTIONS, Prices, RefineConfig};
use amr::tool::{ReadScope, Ripgrep};
use amr::worker::{ModelWorker, read_tools};
use anyhow::{Context, bail, ensure};
use clap::{Args, Parser, Subcommand};

/// A finding at or above the severity threshold.
const EXIT_FINDINGS: u8 = 2;
/// The scan is incomplete, dispatched nothing, or has failed workers.
const EXIT_INCOMPLETE: u8 = 3;

#[derive(Parser)]
#[command(name = "amr", version, about = "Agentic MapReduce security scan")]
struct Cli {
    /// Base URL of the OpenAI-compatible Chat Completions API.
    #[arg(long, env = "AMR_API_BASE_URL", global = true)]
    api_base_url: Option<String>,
    /// Default model of every role.
    #[arg(long, short = 'm', env = "AMR_MODEL", global = true)]
    model: Option<String>,
    /// API key. Prefer the environment variable.
    #[arg(long, env = "AMR_API_KEY", hide_env_values = true, global = true)]
    api_key: Option<String>,
    #[command(subcommand)]
    command: Command,
}

#[derive(Subcommand)]
enum Command {
    /// Scan a repository snapshot and write an audited attempt directory.
    SecurityScan(ScanFlags),
}

#[derive(Args)]
#[allow(clippy::struct_excessive_bools)] // each flag is one command-line switch
struct ScanFlags {
    /// The repository snapshot to scan.
    #[arg(default_value = ".")]
    path: PathBuf,
    /// Run every selected shard to an audited end. Required.
    #[arg(long)]
    completion: bool,
    /// Report format on standard output: markdown or json.
    #[arg(long, default_value = "markdown")]
    format: String,
    /// New attempt directory, outside the scan root.
    #[arg(long)]
    artifacts: Option<PathBuf>,
    /// File with the task text (at most 8,192 bytes).
    #[arg(long, conflicts_with_all = ["task", "plan"])]
    task_file: Option<PathBuf>,
    /// The task text.
    #[arg(long, conflicts_with = "plan")]
    task: Option<String>,
    /// A saved `plan.json` (at most 65,536 bytes).
    #[arg(long)]
    plan: Option<PathBuf>,
    /// The attempt to resume; needs `--completion` and `--plan`.
    #[arg(long)]
    resume_from: Option<PathBuf>,
    /// Signals per Map shard.
    #[arg(long, default_value_t = 40)]
    batch_size: usize,
    /// Workers and model requests in flight.
    #[arg(long, default_value_t = 6)]
    max_concurrency: usize,
    /// Planner turns (1 to 30).
    #[arg(long, default_value_t = 6)]
    planner_turns: usize,
    /// Map turns (1 to 100).
    #[arg(long, default_value_t = 6)]
    map_turns: usize,
    /// Reduce turns (1 to 30).
    #[arg(long, default_value_t = 3)]
    reduce_turns: usize,
    /// Give every Map worker one final turn without tools.
    #[arg(long)]
    map_wrap_up: bool,
    /// Output token limit of every request (1 to 65,536).
    #[arg(long, default_value_t = 4096)]
    scan_output_tokens: u64,
    /// Planner model.
    #[arg(long)]
    planner_model: Option<String>,
    /// Map model.
    #[arg(long)]
    map_model: Option<String>,
    /// Reduce model.
    #[arg(long)]
    reduce_model: Option<String>,
    /// Reducer that removes only named duplicates.
    #[arg(long, conflicts_with = "reduce_deterministic")]
    reduce_dedup_only: bool,
    /// Deterministic reducer with no model call.
    #[arg(long)]
    reduce_deterministic: bool,
    /// Dollar budget of the evidence-led second pass.
    #[arg(long, requires = "refine_prices")]
    refine_budget_usd: Option<f64>,
    /// Second-pass prices per million tokens: INPUT,CACHED,OUTPUT.
    #[arg(long, value_delimiter = ',', requires = "refine_budget_usd")]
    refine_prices: Option<Vec<f64>>,
    /// Questions the second-pass planner may ask (1 to 20).
    #[arg(long)]
    refine_max_questions: Option<usize>,
    /// Give the second pass no record of what the first pass read and reported.
    #[arg(long, requires = "refine_budget_usd")]
    refine_no_ledger: bool,
    /// Plan the second pass and stop before its workers run.
    #[arg(long, requires = "refine_budget_usd")]
    refine_preview: bool,
    /// Second-pass planner model.
    #[arg(long, requires = "refine_budget_usd")]
    refine_planner_model: Option<String>,
    /// Reasoning effort of the second-pass planner.
    #[arg(long, requires = "refine_budget_usd")]
    refine_planner_reasoning_effort: Option<String>,
    /// Second-pass planner prices per million tokens: INPUT,CACHED,OUTPUT.
    #[arg(long, value_delimiter = ',', requires = "refine_budget_usd")]
    refine_planner_prices: Option<Vec<f64>>,
    /// Write the report to this new file instead of standard output.
    #[arg(long)]
    output: Option<PathBuf>,
    /// Exit with code 2 when a finding is at or above this severity.
    #[arg(long, default_value = "P1")]
    severity_threshold: String,
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    let runtime = match tokio::runtime::Runtime::new() {
        Ok(runtime) => runtime,
        Err(error) => {
            eprintln!("Error: {error}");
            return ExitCode::FAILURE;
        }
    };
    match runtime.block_on(run(cli)) {
        Ok(code) => code,
        Err(error) => {
            eprintln!("Error: {error:#}");
            ExitCode::FAILURE
        }
    }
}

async fn run(cli: Cli) -> anyhow::Result<ExitCode> {
    let Command::SecurityScan(flags) = cli.command;
    let threshold: Severity = flags
        .severity_threshold
        .parse()
        .map_err(|error: String| anyhow::anyhow!(error))?;
    let markdown = match flags.format.as_str() {
        "json" => false,
        "markdown" | "md" => true,
        other => bail!("unknown --format `{other}` (expected markdown or json)"),
    };
    let base_url = cli
        .api_base_url
        .context("an API base URL is required: pass --api-base-url or set AMR_API_BASE_URL")?;
    let model = cli
        .model
        .context("a model is required: pass --model or set AMR_MODEL")?;
    let api_key = cli
        .api_key
        .filter(|key| !key.is_empty())
        .context("an API key is required: set AMR_API_KEY")?;

    let cwd = std::env::current_dir()?;
    let output = flags.output.as_ref().map(|path| cwd.join(path));
    let artifacts = flags.artifacts.as_ref().map(|path| cwd.join(path));
    let args = scan_args(&flags, &cwd, model.clone())?;
    let settings = args.validate()?;
    if let Some(path) = &output {
        let parent = path
            .parent()
            .context("report path has no parent")?
            .canonicalize()?;
        ensure!(
            !parent.starts_with(&settings.root),
            "report must be outside the scan root"
        );
    }

    let mut allowed_models = vec![
        settings.planner_model.clone(),
        settings.map_model.clone(),
        settings.reduce_model.clone(),
    ];
    if let Some(planner) = settings
        .refine()
        .and_then(|refine| refine.planner_model.clone())
    {
        allowed_models.push(planner);
    }
    let provider = Arc::new(Governed::new(
        OpenAiChat::new(&base_url, api_key)?,
        RunSettings {
            output_per_request: settings.output_tokens,
            max_in_flight: settings.max_concurrency,
            allowed_models,
            standard_openai: is_standard_openai(&base_url),
        },
    ));
    let rg = Ripgrep::detect();
    let scope = ReadScope::new(&settings.root)?;
    let worker = ModelWorker::new(
        provider.clone(),
        read_tools(scope, rg.as_ref().map(|rg| rg.path.clone())),
        settings.output_tokens,
    );

    eprintln!(
        "Agentic MapReduce scan on {} (task-conditioned)",
        flags.path.display()
    );
    // `harness.json` belongs only to a directory that this scan creates: an
    // existing path may be the scan root, a parent attempt or a link.
    let fresh = artifacts
        .as_ref()
        .is_some_and(|dir| std::fs::symlink_metadata(dir).is_err());
    let budget = || provider.budget_record();
    let result = run_scan(&settings, &worker, Some(&budget)).await;
    if let Some(dir) = artifacts.filter(|dir| fresh && dir.is_dir()) {
        let manifest = harness::manifest(
            &model,
            &settings.map_model,
            rg.as_ref().and_then(|rg| rg.version.as_deref()),
        );
        std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(dir.join("harness.json"))?
            .write_all((serde_json::to_string_pretty(&manifest)? + "\n").as_bytes())?;
    }
    let report = result?;
    write_report(&report, markdown, output.as_deref())?;
    Ok(exit_code(&report, threshold))
}

/// Print the report to standard output, or write it to the new file `output`.
fn write_report(report: &ScanReport, markdown: bool, output: Option<&Path>) -> anyhow::Result<()> {
    let rendered = if markdown {
        render::markdown(report)
    } else {
        String::from_utf8(pretty_json(report)?)?
    };
    if let Some(path) = output {
        std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(path)?
            .write_all(rendered.as_bytes())?;
        eprintln!("Report written to {}", path.display());
    } else {
        let mut stdout = std::io::stdout().lock();
        writeln!(stdout, "{rendered}")?;
        stdout.flush()?;
    }
    Ok(())
}

/// The library settings of `flags`; relative paths resolve against `cwd`.
fn scan_args(flags: &ScanFlags, cwd: &Path, model: String) -> anyhow::Result<ScanArgs> {
    let task = match &flags.task_file {
        Some(path) => {
            let path = cwd.join(path);
            ensure!(
                std::fs::metadata(&path)?.len() <= MAX_TASK_BYTES as u64,
                "task file exceeds {MAX_TASK_BYTES} bytes"
            );
            Some(std::fs::read_to_string(path)?)
        }
        None => flags.task.clone(),
    };
    let reducer = if flags.reduce_dedup_only {
        Some(Reducer::DedupOnly)
    } else if flags.reduce_deterministic {
        Some(Reducer::Deterministic)
    } else {
        None
    };
    let refine = match (flags.refine_budget_usd, &flags.refine_prices) {
        (Some(budget_usd), Some(prices)) => Some(RefineConfig {
            budget_usd,
            max_questions: flags.refine_max_questions.unwrap_or(DEFAULT_MAX_QUESTIONS),
            no_ledger: flags.refine_no_ledger,
            planner_model: flags.refine_planner_model.clone(),
            planner_prices: flags
                .refine_planner_prices
                .as_deref()
                .map(|prices| three_prices(prices, "--refine-planner-prices"))
                .transpose()?,
            planner_reasoning_effort: flags.refine_planner_reasoning_effort.clone(),
            preview: flags.refine_preview,
            prices: three_prices(prices, "--refine-prices")?,
        }),
        _ => None,
    };
    Ok(ScanArgs {
        root: cwd.join(&flags.path),
        artifacts: flags.artifacts.as_ref().map(|path| cwd.join(path)),
        completion: flags.completion,
        task,
        plan: flags.plan.as_ref().map(|path| cwd.join(path)),
        resume_from: flags.resume_from.as_ref().map(|path| cwd.join(path)),
        model,
        planner_model: flags.planner_model.clone(),
        map_model: flags.map_model.clone(),
        reduce_model: flags.reduce_model.clone(),
        planner_turns: flags.planner_turns,
        map_turns: flags.map_turns,
        reduce_turns: flags.reduce_turns,
        map_wrap_up: flags.map_wrap_up,
        batch_size: flags.batch_size,
        max_concurrency: flags.max_concurrency,
        output_tokens: flags.scan_output_tokens,
        reducer,
        refine,
    })
}

fn three_prices(prices: &[f64], flag: &str) -> anyhow::Result<Prices> {
    match prices {
        &[input, cached, output] => Ok([input, cached, output]),
        _ => bail!("{flag} takes three prices: INPUT,CACHED,OUTPUT"),
    }
}

/// Print the summary line and choose the exit code: 2 for a finding at or
/// above the threshold, before 3 for a result that cannot be trusted.
fn exit_code(report: &ScanReport, threshold: Severity) -> ExitCode {
    let over = report.findings_at_or_above(threshold);
    let cost = report
        .execution
        .as_ref()
        .and_then(|execution| execution.estimated_cost_usd)
        .map_or_else(|| "unknown".to_owned(), |cost| format!("${cost:.4}"));
    eprintln!(
        "Selected {} file(s) with signals, {} shard(s); {} finding(s), {over} at/above {threshold:?}. Estimated cost {cost}.",
        report.scanned_files,
        report.shards,
        report.findings.len(),
    );
    let incomplete = report.is_incomplete();
    if incomplete {
        eprintln!(
            "Warning: {} worker(s) failed or the scan did not cover every shard; a clean result cannot be trusted.",
            report.worker_failures
        );
    }
    if over > 0 {
        ExitCode::from(EXIT_FINDINGS)
    } else if incomplete {
        ExitCode::from(EXIT_INCOMPLETE)
    } else {
        ExitCode::SUCCESS
    }
}
