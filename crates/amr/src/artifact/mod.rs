//! Artifacts of a scan attempt: the write-once store and the record types.

pub mod record;
pub mod report;
pub mod store;

pub use store::{ArtifactStore, pretty_json, read_json, read_json_optional};
