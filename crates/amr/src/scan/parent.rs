//! The attempt a scan resumes from. Every reuse decision reads the parent
//! through this type; no stage opens parent files itself.

use std::path::{Path, PathBuf};

use serde_json::{Map, Value};

use crate::artifact::read_json_optional;
use crate::artifact::record::{RecordStatus, WorkerRecord, WorkerRun};
use crate::digest::sha256_hex;
use crate::error::{ArtifactError, ResumeError, ScanError};
use crate::finding::Finding;
use crate::stage::batch::Batch;

/// `config.json` keys that a resume does not compare: they name how this
/// attempt runs, not what its first pass is, or stages that are reused by
/// their own keys.
const EXEMPT_KEYS: [&str; 10] = [
    "mode",
    "resume_from",
    "max_concurrency",
    "reduce_protocol",
    "reduce_dedup_only",
    "reduce_deterministic",
    "escalate",
    "escalate_protocol",
    "refine",
    "refine_protocol",
];

/// Keys that an earlier binary wrote as `null`, or `false`, with the same
/// meaning as absent.
const LEGACY_EMPTY_KEYS: [(&str, Value); 6] = [
    ("replay_reduce_of", Value::Null),
    ("worker", Value::Null),
    ("planner_protocol", Value::Null),
    ("expand_coverage", Value::Bool(false)),
    ("expand_coverage_files", Value::Null),
    ("expand_coverage_budget", Value::Null),
];

/// The part of `config.json` that two attempts must share for one to reuse
/// the other's Map records.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ResumeIdentity(Map<String, Value>);

impl ResumeIdentity {
    /// The identity of a parsed `config.json`, with legacy empty keys
    /// removed.
    ///
    /// # Errors
    /// The config is not a JSON object.
    pub fn from_config(config: &Value) -> Result<Self, ResumeError> {
        let mut fields = config.as_object().cloned().ok_or(ResumeError::Identity)?;
        for key in EXEMPT_KEYS {
            fields.remove(key);
        }
        for (key, empty) in &LEGACY_EMPTY_KEYS {
            if fields.get(*key) == Some(empty) {
                fields.remove(*key);
            }
        }
        Ok(Self(fields))
    }
}

/// A finished or interrupted attempt.
#[derive(Debug)]
pub struct ParentRun {
    dir: PathBuf,
    identity: ResumeIdentity,
    reduce_protocol: Option<u32>,
    plan_sha256: String,
    shards: Option<Vec<Batch>>,
}

impl ParentRun {
    /// Read the attempt in `dir`.
    ///
    /// # Errors
    /// A file is missing or invalid.
    pub fn read(dir: &Path) -> Result<Self, ScanError> {
        let config: Value = crate::artifact::read_json(&dir.join("config.json"))?;
        let plan = dir.join("plan.json");
        let plan_bytes = std::fs::read(&plan).map_err(|source| ArtifactError::Io {
            path: plan.clone(),
            source,
        })?;
        Ok(Self {
            dir: dir.to_path_buf(),
            identity: ResumeIdentity::from_config(&config)?,
            reduce_protocol: config["reduce_protocol"]
                .as_u64()
                .and_then(|protocol| u32::try_from(protocol).ok()),
            plan_sha256: sha256_hex(&plan_bytes),
            shards: read_json_optional(&dir.join("shards.json"))?,
        })
    }

    /// The attempt directory.
    #[must_use]
    pub fn dir(&self) -> &Path {
        &self.dir
    }

    /// The number of leading shards whose records this attempt may reuse:
    /// all of them when the identity, plan and shards are equal, none when
    /// the parent stopped before it wrote its shards.
    ///
    /// # Errors
    /// The identity, the plan or the shards differ.
    pub fn resume_count(
        &self,
        identity: &ResumeIdentity,
        plan_sha256: &str,
        shards: &[Batch],
    ) -> Result<usize, ResumeError> {
        if &self.identity != identity || self.plan_sha256 != plan_sha256 {
            return Err(ResumeError::Identity);
        }
        match &self.shards {
            None => Ok(0),
            Some(parent) if parent.as_slice() == shards => Ok(parent.len()),
            Some(_) => Err(ResumeError::Assignments),
        }
    }

    /// The record `name`, if the parent wrote it.
    ///
    /// # Errors
    /// The record exists and is invalid.
    pub fn record(&self, name: &str) -> Result<Option<WorkerRecord>, ArtifactError> {
        read_json_optional(&self.dir.join(format!("{name}.json")))
    }

    /// The checkpoint of record `name` when its status is complete.
    ///
    /// # Errors
    /// The record exists and is invalid.
    pub fn completed(&self, name: &str) -> Result<Option<WorkerRun>, ArtifactError> {
        Ok(self
            .record(name)?
            .filter(|record| record.status == RecordStatus::Complete)
            .and_then(|record| record.checkpoint))
    }

    /// Whether the parent's reducer ran on exactly `findings` with the
    /// reducer `protocol`, so its reduce records can be reused.
    ///
    /// # Errors
    /// The parent's `map-findings.json` exists and is invalid.
    pub fn same_reducer_inputs(
        &self,
        protocol: u32,
        findings: &[Finding],
    ) -> Result<bool, ScanError> {
        if self.reduce_protocol != Some(protocol) {
            return Ok(false);
        }
        let path = self.dir.join("map-findings.json");
        let Some(saved) = read_json_optional::<Value>(&path)? else {
            return Ok(false);
        };
        let current = serde_json::to_value(findings)
            .map_err(|source| ArtifactError::Json { path, source })?;
        Ok(saved == current)
    }

    /// A file of the parent, parsed, if it exists.
    ///
    /// # Errors
    /// The file exists and is invalid.
    pub fn read_optional<T: serde::de::DeserializeOwned>(
        &self,
        name: &str,
    ) -> Result<Option<T>, ArtifactError> {
        read_json_optional(&self.dir.join(name))
    }

    /// Names of the parent's files, sorted.
    ///
    /// # Errors
    /// The directory cannot be listed.
    pub fn file_names(&self) -> Result<Vec<String>, ArtifactError> {
        let entries = std::fs::read_dir(&self.dir).map_err(|source| ArtifactError::Io {
            path: self.dir.clone(),
            source,
        })?;
        let mut names: Vec<String> = entries
            .filter_map(|entry| entry.ok()?.file_name().into_string().ok())
            .collect();
        names.sort();
        Ok(names)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn identity_should_ignore_exempt_and_legacy_empty_keys() {
        let old = json!({"agent_version": "0.30.0", "mode": "generated", "expand_coverage": false,
            "expand_coverage_files": null, "worker": null, "refine": {"budget_usd": 1.0}});
        let new = json!({"agent_version": "0.30.0", "mode": "saved", "resume_from": "/x"});
        assert_eq!(
            ResumeIdentity::from_config(&old).unwrap(),
            ResumeIdentity::from_config(&new).unwrap()
        );
        let other = json!({"agent_version": "0.31.0"});
        assert_ne!(
            ResumeIdentity::from_config(&old).unwrap(),
            ResumeIdentity::from_config(&other).unwrap()
        );
        let on = json!({"agent_version": "0.30.0", "expand_coverage": true});
        assert_ne!(
            ResumeIdentity::from_config(&new).unwrap(),
            ResumeIdentity::from_config(&on).unwrap()
        );
    }
}
