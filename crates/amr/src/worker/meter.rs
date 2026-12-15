//! The spend meter of a refinement: a dollar cap shared by the planner and
//! the workers, checked before each worker starts and at turn boundaries.

use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

use crate::provider::Usage;
use crate::stage::refine::{Prices, priced};

/// A dollar cap with the requests in flight reserved at the typical cost of
/// one request. Requests already in flight may still exceed the cap.
#[derive(Debug)]
pub struct SpendMeter {
    cap: f64,
    prices: Prices,
    state: Mutex<MeterState>,
    stop: AtomicBool,
}

#[derive(Debug, Default, Clone, Copy)]
struct MeterState {
    spent: f64,
    /// Request cost assumed before any request is reported.
    seed: f64,
    recorded: f64,
    requests: u64,
    running: usize,
}

impl MeterState {
    fn typical_request(&self) -> f64 {
        if self.requests == 0 {
            self.seed
        } else {
            self.recorded / self.requests as f64
        }
    }
}

impl SpendMeter {
    /// `spent` is what earlier attempts already paid toward the cap;
    /// `request_estimate` is the request cost assumed until one is reported.
    #[must_use]
    pub fn new(cap: f64, prices: Prices, spent: f64, request_estimate: f64) -> Self {
        let meter = Self {
            cap,
            prices,
            state: Mutex::new(MeterState {
                spent,
                seed: request_estimate.max(0.0),
                ..MeterState::default()
            }),
            stop: AtomicBool::new(false),
        };
        let state = meter.lock();
        meter.check(&state);
        drop(state);
        meter
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, MeterState> {
        // The state holds plain numbers; a panic while it was held cannot
        // leave it inconsistent, so a poisoned lock is still usable.
        self.state
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    /// Count the usage of one request.
    pub fn record(&self, usage: &Usage) {
        let cost = priced(
            self.prices,
            [
                usage.input_tokens,
                usage.cache_read_tokens,
                usage.output_tokens,
                usage.cache_write_tokens,
            ],
        );
        let mut state = self.lock();
        state.spent += cost;
        state.recorded += cost;
        state.requests += 1;
        self.check(&state);
    }

    fn check(&self, state: &MeterState) {
        if state.spent + state.running as f64 * state.typical_request() >= self.cap {
            self.stop.store(true, Ordering::Release);
        }
    }

    /// Reserve room for one more worker, or stop and refuse.
    pub fn try_start(&self) -> bool {
        let mut state = self.lock();
        let reserve = (state.running + 1) as f64 * state.typical_request();
        if self.stopped() || state.spent + reserve >= self.cap {
            self.stop.store(true, Ordering::Release);
            return false;
        }
        state.running += 1;
        true
    }

    /// Release the reservation of a finished worker.
    pub fn finish(&self) {
        let mut state = self.lock();
        state.running = state.running.saturating_sub(1);
    }

    /// Whether the cap is reached.
    #[must_use]
    pub fn stopped(&self) -> bool {
        self.stop.load(Ordering::Acquire)
    }

    /// Dollars spent, earlier attempts included.
    #[must_use]
    pub fn spent(&self) -> f64 {
        self.lock().spent
    }

    /// The cap.
    #[must_use]
    pub fn cap(&self) -> f64 {
        self.cap
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn meter_should_refuse_a_worker_whose_reservation_reaches_the_cap() {
        let meter = SpendMeter::new(1.0, [1e6, 0.0, 0.0], 0.0, 0.4);
        assert!(meter.try_start());
        assert!(meter.try_start());
        assert!(!meter.try_start());
        assert!(meter.stopped());
    }

    #[test]
    fn meter_should_stop_when_spend_reaches_the_cap() {
        let meter = SpendMeter::new(1.0, [1e6, 0.0, 0.0], 0.0, 0.0);
        meter.record(&Usage {
            input_tokens: 1,
            ..Usage::default()
        });
        assert!(meter.stopped());
        assert!((meter.spent() - 1.0).abs() < 1e-12);
    }
}
