//! Scan settings: the raw arguments, their one validation, and the run
//! identity that `config.json` records.

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::error::ConfigError;
use crate::stage::plan::{COMPLETION_FILE_LIMIT, PLANNER_PROTOCOL};
use crate::stage::reduce::Reducer;
use crate::stage::refine::{MAX_QUESTIONS_LIMIT, REFINE_PROTOCOL, RefineConfig};

/// The artifact compatibility version. A resume compares it, so it stays
/// equal to the version of the binary that wrote the saved runs.
pub const AGENT_VERSION: &str = "0.30.0";
/// The checkpoint layout version.
pub const CHECKPOINT_SCHEMA: u32 = 2;

/// Where the plan comes from.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PlanSource {
    /// A planner writes it for `task`.
    Generate {
        /// The task text.
        task: String,
    },
    /// A saved `plan.json`.
    Saved(PathBuf),
}

impl PlanSource {
    /// The `mode` word of the artifacts.
    #[must_use]
    pub fn mode(&self) -> &'static str {
        match self {
            Self::Generate { .. } => "generated",
            Self::Saved(_) => "saved",
        }
    }
}

/// The second pass after Map.
#[derive(Debug, Clone, PartialEq)]
pub enum SecondPass {
    /// None.
    None,
    /// Evidence-led refinement.
    Refine(RefineConfig),
}

/// The arguments of one scan, before validation.
#[derive(Debug, Clone, Default)]
pub struct ScanArgs {
    /// The scan root.
    pub root: PathBuf,
    /// The new attempt directory.
    pub artifacts: Option<PathBuf>,
    /// `--completion`.
    pub completion: bool,
    /// The task text.
    pub task: Option<String>,
    /// A saved plan.
    pub plan: Option<PathBuf>,
    /// The attempt to resume.
    pub resume_from: Option<PathBuf>,
    /// The default model.
    pub model: String,
    /// Planner model; the default model when none.
    pub planner_model: Option<String>,
    /// Map model; the default model when none.
    pub map_model: Option<String>,
    /// Reduce model; the default model when none.
    pub reduce_model: Option<String>,
    /// Planner turns.
    pub planner_turns: usize,
    /// Map turns.
    pub map_turns: usize,
    /// Reduce turns.
    pub reduce_turns: usize,
    /// One final no-tools Map turn.
    pub map_wrap_up: bool,
    /// Signals per Map shard.
    pub batch_size: usize,
    /// Workers and requests in flight.
    pub max_concurrency: usize,
    /// Output tokens of every request.
    pub output_tokens: u64,
    /// The reducer.
    pub reducer: Option<Reducer>,
    /// The refinement settings.
    pub refine: Option<RefineConfig>,
}

/// Validated settings of one scan.
#[derive(Debug, Clone)]
pub struct ScanSettings {
    /// The canonical scan root.
    pub root: PathBuf,
    /// The new attempt directory.
    pub artifacts: PathBuf,
    /// Where the plan comes from.
    pub plan: PlanSource,
    /// The attempt to resume.
    pub resume_from: Option<PathBuf>,
    /// Planner model.
    pub planner_model: String,
    /// Map model.
    pub map_model: String,
    /// Reduce model.
    pub reduce_model: String,
    /// Planner turns.
    pub planner_turns: usize,
    /// Map turns.
    pub map_turns: usize,
    /// Reduce turns.
    pub reduce_turns: usize,
    /// One final no-tools Map turn.
    pub map_wrap_up: bool,
    /// Signals per Map shard.
    pub batch_size: usize,
    /// Workers in flight.
    pub max_concurrency: usize,
    /// Output tokens of every request.
    pub output_tokens: u64,
    /// The reducer.
    pub reducer: Reducer,
    /// The second pass.
    pub second_pass: SecondPass,
}

fn invalid(message: &str) -> ConfigError {
    ConfigError::Invalid(message.to_owned())
}

fn in_range(name: &str, value: usize, low: usize, high: usize) -> Result<(), ConfigError> {
    if (low..=high).contains(&value) {
        Ok(())
    } else {
        Err(ConfigError::Invalid(format!(
            "{name} must be between {low} and {high}"
        )))
    }
}

impl ScanArgs {
    /// Validate every setting and setting combination.
    ///
    /// # Errors
    /// A value is out of range or the combination is not a supported scan.
    pub fn validate(self) -> Result<ScanSettings, ConfigError> {
        if !self.root.is_dir() {
            return Err(ConfigError::Invalid(format!(
                "scan path is not a readable directory: {}",
                self.root.display()
            )));
        }
        let root = self
            .root
            .canonicalize()
            .map_err(|error| ConfigError::Invalid(format!("{}: {error}", self.root.display())))?;
        if !self.completion {
            return Err(invalid("this build runs only completion scans"));
        }
        let artifacts = self
            .artifacts
            .ok_or_else(|| invalid("a completion scan needs an artifact directory"))?;
        let plan = match (self.task, self.plan) {
            (Some(task), None) => PlanSource::Generate { task },
            (None, Some(path)) => PlanSource::Saved(path),
            _ => {
                return Err(invalid(
                    "a scan needs exactly one of a task and a saved plan",
                ));
            }
        };
        if self.resume_from.is_some() && !matches!(plan, PlanSource::Saved(_)) {
            return Err(invalid("resume requires a saved completion plan"));
        }
        in_range("planner turns", self.planner_turns, 1, 30)?;
        in_range("map turns", self.map_turns, 1, 100)?;
        in_range("reduce turns", self.reduce_turns, 1, 30)?;
        if self.batch_size == 0 || self.max_concurrency == 0 {
            return Err(invalid("batch size and concurrency must be positive"));
        }
        if !(1..=65_536).contains(&self.output_tokens) {
            return Err(invalid("scan output tokens must be between 1 and 65536"));
        }
        let reducer = self.reducer.unwrap_or(Reducer::Agent);
        let second_pass = match self.refine {
            None => SecondPass::None,
            Some(refine) => {
                let valid_amount = |amount: f64| amount.is_finite() && amount >= 0.0;
                let valid = reducer != Reducer::DedupOnly
                    && (1..=MAX_QUESTIONS_LIMIT).contains(&refine.max_questions)
                    && valid_amount(refine.budget_usd)
                    && refine
                        .prices
                        .iter()
                        .chain(refine.planner_prices.iter().flatten())
                        .all(|price| valid_amount(*price));
                if !valid {
                    return Err(ConfigError::Invalid(format!(
                        "refinement needs a completion map-reduce scan with in-process workers, 1 to {MAX_QUESTIONS_LIMIT} questions, a finite non-negative budget and prices, and no escalation, dedup-only reducer, reducer replay or plan-only run"
                    )));
                }
                if refine.preview
                    && (self.resume_from.is_none() || !matches!(plan, PlanSource::Saved(_)))
                {
                    return Err(invalid(
                        "a refinement preview needs a saved plan and a finished first pass to resume",
                    ));
                }
                SecondPass::Refine(refine)
            }
        };
        let model = |choice: Option<String>| choice.unwrap_or_else(|| self.model.clone());
        Ok(ScanSettings {
            root,
            artifacts,
            plan,
            resume_from: self.resume_from,
            planner_model: model(self.planner_model),
            map_model: model(self.map_model),
            reduce_model: model(self.reduce_model),
            planner_turns: self.planner_turns,
            map_turns: self.map_turns,
            reduce_turns: self.reduce_turns,
            map_wrap_up: self.map_wrap_up,
            batch_size: self.batch_size,
            max_concurrency: self.max_concurrency,
            output_tokens: self.output_tokens,
            reducer,
            second_pass,
        })
    }
}

impl ScanSettings {
    /// The refinement settings, if the second pass is a refinement.
    #[must_use]
    pub fn refine(&self) -> Option<&RefineConfig> {
        match &self.second_pass {
            SecondPass::Refine(refine) => Some(refine),
            SecondPass::None => None,
        }
    }
}

#[allow(clippy::trivially_copy_pass_by_ref)] // serde passes a reference
fn is_false(value: &bool) -> bool {
    !value
}

/// `config.json`: the identity a resume compares. Fields are in
/// alphabetical order, as the fork wrote them.
#[allow(clippy::struct_excessive_bools)] // the artifact format has these flags
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RunIdentity {
    /// [`AGENT_VERSION`].
    pub agent_version: String,
    /// Signals per Map shard.
    pub batch_size: usize,
    /// [`CHECKPOINT_SCHEMA`].
    pub checkpoint_schema: u32,
    /// Always true.
    pub completion: bool,
    /// The file size limit.
    pub file_limit: u64,
    /// Map turns.
    pub map_max_turns: usize,
    /// Map model.
    pub map_model: Option<String>,
    /// Present and true with a Map wrap-up turn.
    #[serde(default, skip_serializing_if = "is_false")]
    pub map_wrap_up: bool,
    /// Workers in flight.
    pub max_concurrency: usize,
    /// `generated` or `saved`.
    pub mode: String,
    /// Planner turns.
    pub plan_max_turns: usize,
    /// Always false.
    pub plan_only: bool,
    /// The plan's planner protocol.
    pub planner_protocol: Option<u64>,
    /// Present and true with the dedup-only reducer.
    #[serde(default, skip_serializing_if = "is_false")]
    pub reduce_dedup_only: bool,
    /// Present and true with the deterministic reducer.
    #[serde(default, skip_serializing_if = "is_false")]
    pub reduce_deterministic: bool,
    /// Reduce turns.
    pub reduce_max_turns: usize,
    /// Reduce model.
    pub reduce_model: Option<String>,
    /// The reducer's protocol.
    pub reduce_protocol: u32,
    /// The refinement settings.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub refine: Option<RefineConfig>,
    /// [`REFINE_PROTOCOL`] with a refinement.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub refine_protocol: Option<u32>,
    /// Always null.
    pub replay_reduce_of: Option<PathBuf>,
    /// `git rev-parse HEAD` of the scan root.
    pub repo_commit: Option<String>,
    /// The canonical scan root.
    pub repo_root: PathBuf,
    /// The resumed attempt.
    pub resume_from: Option<PathBuf>,
    /// Always false.
    pub single_agent: bool,
    /// Always null: in-process workers.
    pub worker: Option<serde_json::Value>,
}

impl RunIdentity {
    /// The identity of `settings`; `planner_protocol` is the plan's.
    #[must_use]
    pub fn new(settings: &ScanSettings, planner_protocol: Option<u64>) -> Self {
        let refine = settings.refine().cloned();
        Self {
            agent_version: AGENT_VERSION.to_owned(),
            batch_size: settings.batch_size,
            checkpoint_schema: CHECKPOINT_SCHEMA,
            completion: true,
            file_limit: COMPLETION_FILE_LIMIT,
            map_max_turns: settings.map_turns,
            map_model: Some(settings.map_model.clone()),
            map_wrap_up: settings.map_wrap_up,
            max_concurrency: settings.max_concurrency,
            mode: settings.plan.mode().to_owned(),
            plan_max_turns: settings.planner_turns,
            plan_only: false,
            planner_protocol,
            reduce_dedup_only: settings.reducer == Reducer::DedupOnly,
            reduce_deterministic: settings.reducer == Reducer::Deterministic,
            reduce_max_turns: settings.reduce_turns,
            reduce_model: Some(settings.reduce_model.clone()),
            reduce_protocol: settings.reducer.protocol(),
            refine_protocol: refine.as_ref().map(|_| REFINE_PROTOCOL),
            refine,
            replay_reduce_of: None,
            repo_commit: head_commit(&settings.root),
            repo_root: settings.root.clone(),
            resume_from: settings.resume_from.clone(),
            single_agent: false,
            worker: None,
        }
    }
}

/// The planner protocol `config.json` records: the current one for a
/// generated plan, else the saved plan's, read before the plan is validated.
#[must_use]
pub fn planner_protocol(source: &PlanSource) -> Option<u64> {
    match source {
        PlanSource::Generate { .. } => Some(u64::from(PLANNER_PROTOCOL)),
        PlanSource::Saved(path) => std::fs::metadata(path)
            .ok()
            .filter(|meta| meta.len() <= crate::stage::plan::MAX_PLAN_FILE_BYTES)
            .and_then(|_| std::fs::read(path).ok())
            .and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok())
            .and_then(|plan| plan["planner_protocol"].as_u64()),
    }
}

/// `git rev-parse HEAD` in `root`, or none outside a repository.
#[must_use]
pub fn head_commit(root: &Path) -> Option<String> {
    let output = std::process::Command::new("git")
        .arg("-C")
        .arg(root)
        .args(["rev-parse", "HEAD"])
        .output()
        .ok()?;
    if !output.status.success() {
        return None;
    }
    let commit = String::from_utf8(output.stdout).ok()?.trim().to_owned();
    (!commit.is_empty()).then_some(commit)
}
