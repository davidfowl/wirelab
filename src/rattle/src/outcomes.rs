//! One terminal report per exchange, beginning with the first request byte.
//! Waiting on an idle connection never starts an exchange.

use std::sync::atomic::{AtomicU64, Ordering};

/// Why an exchange ended. A status code alone cannot distinguish a handler's
/// 503 from a refusal by the server's request body budget.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum ExchangeOutcome {
    /// The response or protocol callback finished, whatever status the handler chose.
    Completed,
    /// The server refused a request, including a truncated one (RFC 9112 §8).
    Rejected,
    /// The server could not reserve capacity for a buffered request body.
    Overloaded,
    /// The handler, producer or protocol callback failed or broke its contract.
    ApplicationFailed,
    /// The connection failed for a reason other than a deadline.
    TransportFailed,
    /// The host stopped the exchange.
    Cancelled,
    HeaderTimeout,
    BodyTimeout,
    ResponseTimeout,
    HandoffTimeout,
}

impl ExchangeOutcome {
    const COUNT: usize = 10;
    pub const ALL: [Self; Self::COUNT] = [
        Self::Completed, Self::Rejected, Self::Overloaded, Self::ApplicationFailed,
        Self::TransportFailed, Self::Cancelled, Self::HeaderTimeout, Self::BodyTimeout,
        Self::ResponseTimeout, Self::HandoffTimeout,
    ];
}

/// Called concurrently on server workers. Return promptly and do not panic.
/// Only the outcome crosses this boundary, never request or response data.
pub trait ExchangeObserver: Send + Sync {
    fn ended(&self, outcome: ExchangeOutcome);
}

/// Counts that can be shared across listeners. Each bucket is independently
/// atomic. Read after workers join for a consistent set of final totals.
#[derive(Default)]
pub struct ServerMetrics {
    counts: [AtomicU64; ExchangeOutcome::COUNT],
}

impl ServerMetrics {
    pub fn new() -> Self { Self::default() }

    /// A custom observer can delegate to these same counters.
    pub fn record(&self, outcome: ExchangeOutcome) {
        // No other data is published through the count.
        self.counts[outcome as usize].fetch_add(1, Ordering::Relaxed);
    }

    pub fn count(&self, outcome: ExchangeOutcome) -> u64 {
        self.counts[outcome as usize].load(Ordering::Relaxed)
    }
}

impl ExchangeObserver for ServerMetrics {
    fn ended(&self, outcome: ExchangeOutcome) { self.record(outcome); }
}


// Keep terminal reporting outside the parser and the handler. All exits,
// including a failed write and a switch to another protocol, leave this
// scope exactly once. A later request gets an independent record.
pub(super) struct Exchange<'a> {
    pub observer: Option<&'a dyn ExchangeObserver>,
    pub worker: Option<&'a crate::shutdown::Worker<'a>>,
    pub outcome: ExchangeOutcome,
}

impl Drop for Exchange<'_> {
    fn drop(&mut self) {
        if let Some(observer) = self.observer {
            // A forced shutdown interrupts blocked reads and writes. During
            // ordinary grace a completed handler can still finish normally.
            let outcome = if self.worker.is_some_and(|slot| slot.cancelled()) {
                ExchangeOutcome::Cancelled
            } else { self.outcome };
            observer.ended(outcome);
        }
    }
}

impl<T> crate::phase::Phase<'_, T> {
    // A host timeout before our own deadline is a transport failure (#14).
    pub(super) fn read_failure(&self, timeout: ExchangeOutcome) -> Option<ExchangeOutcome> {
        if self.expired { Some(timeout) }
        else { self.read_error.map(|_| ExchangeOutcome::TransportFailed) }
    }
}
