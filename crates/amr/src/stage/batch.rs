//! Bounded batches of signals, one per Map worker.

use serde::{Deserialize, Serialize};

use super::select::Signal;

/// Size, in bytes, above which a batch closes before the next signal.
pub const BATCH_BYTE_LIMIT: usize = 12_000;
/// Fixed per-signal overhead counted toward [`BATCH_BYTE_LIMIT`].
const SIGNAL_OVERHEAD_BYTES: usize = 96;

/// One worker assignment.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Batch {
    /// `shard-NNNN`, dense from zero.
    pub id: String,
    /// The signals, in signal order.
    pub signals: Vec<Signal>,
}

impl Batch {
    /// Distinct files of the batch, sorted.
    #[must_use]
    pub fn files(&self) -> Vec<String> {
        self.signals
            .iter()
            .map(|signal| signal.file.to_string_lossy().replace('\\', "/"))
            .collect::<std::collections::BTreeSet<_>>()
            .into_iter()
            .collect()
    }
}

/// The size a signal counts toward the byte limit.
#[must_use]
pub fn signal_size(signal: &Signal) -> usize {
    signal.file.as_os_str().len()
        + signal.evidence.len()
        + signal.selector_id.len()
        + SIGNAL_OVERHEAD_BYTES
}

/// Split `signals` in order into batches of at most `max_signals` signals.
/// A batch also closes before a signal that would bring it above
/// [`BATCH_BYTE_LIMIT`]; a single signal above the limit gets its own batch.
#[must_use]
pub fn bounded_batches(signals: &[Signal], max_signals: usize) -> Vec<Batch> {
    let max_signals = max_signals.max(1);
    let mut batches = Vec::new();
    let mut pending: Vec<Signal> = Vec::new();
    let mut bytes = 0;
    for signal in signals {
        let size = signal_size(signal);
        if !pending.is_empty() && (pending.len() >= max_signals || bytes + size > BATCH_BYTE_LIMIT)
        {
            batches.push(Batch {
                id: shard_id(batches.len()),
                signals: std::mem::take(&mut pending),
            });
            bytes = 0;
        }
        pending.push(signal.clone());
        bytes += size;
    }
    if !pending.is_empty() {
        batches.push(Batch {
            id: shard_id(batches.len()),
            signals: pending,
        });
    }
    batches
}

/// The identifier of the batch at `index`.
#[must_use]
pub fn shard_id(index: usize) -> String {
    format!("shard-{index:04}")
}

#[cfg(test)]
mod tests {
    use super::*;
    use proptest::prelude::*;

    fn signal(file: &str, evidence: &str) -> Signal {
        Signal {
            file: file.into(),
            line: Some(1),
            byte_range: Some((0, 1)),
            selector_id: "r".into(),
            evidence: evidence.into(),
        }
    }

    #[test]
    fn bounded_batches_should_close_at_the_count_limit() {
        let signals: Vec<_> = (0..5).map(|_| signal("a", "x")).collect();
        let sizes: Vec<_> = bounded_batches(&signals, 2)
            .iter()
            .map(|b| b.signals.len())
            .collect();
        assert_eq!(sizes, vec![2, 2, 1]);
    }

    #[test]
    fn bounded_batches_should_close_at_the_byte_limit() {
        let big = "x".repeat(7_000);
        let signals = vec![signal("a", &big), signal("a", &big)];
        assert_eq!(bounded_batches(&signals, 10).len(), 2);
    }

    #[test]
    fn bounded_batches_should_number_batches_densely() {
        let signals: Vec<_> = (0..3).map(|_| signal("a", "x")).collect();
        let ids: Vec<_> = bounded_batches(&signals, 1)
            .into_iter()
            .map(|b| b.id)
            .collect();
        assert_eq!(ids, vec!["shard-0000", "shard-0001", "shard-0002"]);
    }

    fn arb_signals() -> impl Strategy<Value = Vec<Signal>> {
        prop::collection::vec(("[a-z]{1,8}", ".{0,400}"), 0..60).prop_map(|items| {
            items
                .into_iter()
                .map(|(file, evidence)| signal(&file, &evidence))
                .collect()
        })
    }

    proptest! {
        #[test]
        fn concatenated_batches_should_equal_the_input(signals in arb_signals(), max in 1usize..12) {
            let batches = bounded_batches(&signals, max);
            let flat: Vec<Signal> = batches.iter().flat_map(|b| b.signals.clone()).collect();
            prop_assert_eq!(flat, signals);
        }

        #[test]
        fn no_batch_should_exceed_the_count_limit(signals in arb_signals(), max in 1usize..12) {
            prop_assert!(bounded_batches(&signals, max).iter().all(|b| b.signals.len() <= max && !b.signals.is_empty()));
        }

        #[test]
        fn a_batch_should_exceed_the_byte_limit_only_with_one_signal(signals in arb_signals(), max in 1usize..12) {
            for batch in bounded_batches(&signals, max) {
                let bytes: usize = batch.signals.iter().map(signal_size).sum();
                prop_assert!(bytes <= BATCH_BYTE_LIMIT || batch.signals.len() == 1);
            }
        }
    }
}
