//! Agentic `MapReduce`: a planner turns a task into selectors, deterministic
//! selection and batching split the repository into shards, Map workers judge
//! each shard, and a reducer merges the findings into one report.
#![deny(missing_docs)]
// A failed assertion in a test is the intended panic.
#![cfg_attr(test, allow(clippy::unwrap_used, clippy::expect_used))]

pub mod answer;
pub mod artifact;
pub mod digest;
pub mod error;
pub mod finding;
pub mod provider;
pub mod scan;
pub mod stage;
pub mod tool;
pub mod worker;
