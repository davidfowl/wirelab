//! #441, spec/OVERLOAD.md. An optional shared reading of CPU and memory for new work.
use crate::pressure::{Limits, Pressure, OPEN};
use std::io;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

type Clock = dyn Fn() -> Duration + Send + Sync;

/// Opt-in admission control shared by listeners in one resource domain. Clone
/// the handle into each `ServerOptions`. The host publishes once at the end of
/// each sampling interval. Requests only read the latest decision.
#[derive(Clone)]
pub struct AdmissionPressure {
    shared: Arc<Shared>,
}

struct Shared {
    limits: Limits,
    max_age: u64,
    clock: Box<Clock>,
    // One word, so a reader never sees the mode of one sample with the time of
    // another: two bits of mode, sixteen of cool samples and the publication
    // time in ms. Zero is Open. It stands for no reading as well.
    latest: AtomicU64,
}

const COOL: u32 = 2;
const TIME: u32 = 18;

impl AdmissionPressure {
    /// Thresholds in thousandths of the CPU or memory budget. Require
    /// low < drain < refuse ≤ 1000, 1–65535 consecutive cool samples for
    /// recovery and a reading that lasts at least 1 ms.
    pub fn new(low: u32, drain: u32, refuse: u32, recovery: u32, max_age: Duration) -> io::Result<Self> {
        let start = Instant::now();
        Self::with_clock(low, drain, refuse, recovery, max_age, move || start.elapsed())
    }

    /// Like `new`, with the host's own monotonic clock. A test can advance it.
    pub fn with_clock(low: u32, drain: u32, refuse: u32, recovery: u32, max_age: Duration,
                      clock: impl Fn() -> Duration + Send + Sync + 'static) -> io::Result<Self> {
        let limits = Limits { low, drain, refuse, recovery };
        let max_age = u64::try_from(max_age.as_millis()).unwrap_or(u64::MAX);
        if max_age == 0 || (Pressure { mode: OPEN, cool: 0 }).sample(&limits, 0, 0).is_none() {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "invalid pressure limits"));
        }
        Ok(Self { shared: Arc::new(Shared { limits, max_age, clock: Box::new(clock), latest: AtomicU64::new(0) }) })
    }

    /// Publish a fresh pair in thousandths. Cut an actual overrun to 1000
    /// before calling. A value above 1000 means missing telemetry.
    pub fn publish(&self, cpu: u32, memory: u32) {
        let shared = &*self.shared;
        // Several publishers take turns here. Each sample counts once.
        let _ = shared.latest.fetch_update(Ordering::AcqRel, Ordering::Acquire, |word| {
            let now = shared.now();
            let next = shared.current(word, now).sample(&shared.limits, cpu, memory)?;
            Some(if next.mode == OPEN { 0 } else { now << TIME | u64::from(next.cool) << COOL | u64::from(next.mode) })
        });
    }

    /// Discard the last reading and return to fixed limits.
    pub fn unavailable(&self) { self.shared.latest.store(0, Ordering::Release); }

    /// Zero for open, one for drain and two for refuse.
    pub(crate) fn mode(&self) -> u32 {
        // Load first. The clock is then never behind the publication.
        let word = self.shared.latest.load(Ordering::Acquire);
        if word == 0 { OPEN } else { self.shared.current(word, self.shared.now()).mode }
    }
}

impl Shared {
    // Whole milliseconds round an age by less than one. A reading can end that
    // much early and never late.
    fn now(&self) -> u64 {
        u64::try_from((self.clock)().as_millis()).unwrap_or(u64::MAX).min(u64::MAX >> TIME)
    }

    // A stalled publisher cannot hold the server closed. A later sample also
    // starts from Open after a gap, even if no request saw the reading expire.
    fn current(&self, word: u64, now: u64) -> Pressure {
        if word == 0 || now.saturating_sub(word >> TIME) >= self.max_age { return Pressure { mode: OPEN, cool: 0 }; }
        Pressure { mode: (word & 3) as u32, cool: (word >> COOL & 0xffff) as u32 }
    }
}
