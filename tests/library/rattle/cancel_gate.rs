// Only in the probe library. One gate for a single listener and worker.
use std::sync::{Condvar, Mutex};

enum State { Idle, Armed(usize), Paused }

pub struct Gate {
    state: Mutex<State>,
    changed: Condvar,
}

impl Gate {
    pub(super) fn new() -> Self {
        Self { state: Mutex::new(State::Idle), changed: Condvar::new() }
    }

    // Four line endings after abcd complete the chunk and trailer section.
    pub fn arm(&self, lines: usize) {
        *self.state.lock().unwrap() = State::Armed(lines);
    }

    pub fn wait_read(&self) {
        let state = self.state.lock().unwrap();
        let _guard = self.changed.wait_while(state, |g| !matches!(g, State::Paused)).unwrap();
    }

    pub fn release_read(&self) {
        *self.state.lock().unwrap() = State::Idle;
        self.changed.notify_all();
    }

    pub(super) fn completed(&self, bytes: &[u8]) {
        let mut state = self.state.lock().unwrap();
        let State::Armed(left) = &mut *state else { return; };
        *left = left.saturating_sub(bytes.iter().filter(|b| **b == b'\n').count());
        if *left != 0 { return; }
        *state = State::Paused;
        self.changed.notify_all();
        let _guard = self.changed.wait_while(state, |g| matches!(g, State::Paused)).unwrap();
    }
}
