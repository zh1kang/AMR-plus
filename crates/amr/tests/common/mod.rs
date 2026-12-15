//! Fixture helpers shared by the golden tests.
#![allow(dead_code, clippy::unwrap_used, clippy::expect_used)]

use std::path::{Path, PathBuf};

use amr::artifact::record::{WorkerFailure, WorkerRecord, WorkerResult, WorkerRun};
use amr::error::WorkerError;

/// The copied held-out runs.
pub fn fixtures() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/heldout")
}

/// The canonical dvna snapshot copy.
pub fn snapshot() -> PathBuf {
    fixtures()
        .join("amr/snapshots/realvuln-dvna")
        .canonicalize()
        .unwrap()
}

/// Parse a JSON file.
pub fn read<T: serde::de::DeserializeOwned>(path: &Path) -> T {
    serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap()
}

/// The saved record as the worker result it stands for. Absolute paths in
/// the answer and the reads name the snapshot where the run happened; they
/// are moved to `root`.
pub fn result_of(record: &WorkerRecord, saved_root: &str, root: &Path) -> WorkerResult {
    let Some(text) = &record.response else {
        return Err(WorkerFailure::NotRun(
            record.error.clone().unwrap_or_default(),
        ));
    };
    let root = root.to_string_lossy();
    let mut reads = record.reads.clone().unwrap_or_default();
    for read in &mut reads {
        read.path = read.path.replace(saved_root, &root);
    }
    let run = WorkerRun {
        text: text.replace(saved_root, &root),
        reads,
        ..WorkerRun::default()
    };
    match &record.error {
        None => Ok(run),
        Some(reason) => Err(WorkerFailure::Run(WorkerError {
            reason: reason.clone(),
            outcome: record.outcome,
            run: Box::new(run),
        })),
    }
}
