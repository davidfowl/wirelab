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
    pub const ALL: [Self; 10] = [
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
    counts: [AtomicU64; ExchangeOutcome::ALL.len()],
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
