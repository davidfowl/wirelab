//! Only a snapshot of the current job is retained. Slow event readers can
//! skip intermediate counts, but never switch silently to the next upload.
use super::{empty, method_not_allowed};
use http11::{Request, RequestBody, Response};
use std::io::Read;
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

// Stop holding an observer worker before the server's 30 second write deadline.
const EVENT_WINDOW_SECS: u64 = 20;

#[derive(Clone, Copy, Default, PartialEq)]
enum Phase {
    #[default]
    Idle,
    Running,
    Done,
    Aborted,
}

#[derive(Clone, Copy, Default, PartialEq)]
struct Status {
    generation: u64,
    phase: Phase,
    records: usize,
}

impl Status {
    fn line(self) -> String {
        let name = match self.phase {
            Phase::Idle => "idle",
            Phase::Running => "running",
            Phase::Done => "done",
            Phase::Aborted => "aborted",
        };
        format!("{name} {}\n", self.records)
    }
}

#[derive(Default)]
pub struct Jobs {
    state: Mutex<Status>,
    changed: Condvar,
}

impl Jobs {
    pub fn handle(self: &Arc<Self>, request: &Request, input: &mut RequestBody<'_>) -> Response {
        match (request.path(), request.method.as_str()) {
            ("/jobs", "POST") => self.upload(input),
            ("/jobs", "GET") => Response::from_string(200, self.snapshot().line()),
            ("/jobs/events", "GET") => self.events(),
            ("/jobs", _) => method_not_allowed(b"GET, POST"),
            _ => method_not_allowed(b"GET"),
        }
    }

    fn snapshot(&self) -> Status { *self.state.lock().unwrap() }

    fn upload(&self, input: &mut RequestBody<'_>) -> Response {
        {
            let mut state = self.state.lock().unwrap();
            if state.phase == Phase::Running { return empty(409); }
            let Some(generation) = state.generation.checked_add(1) else { return empty(503) };
            *state = Status { generation, phase: Phase::Running, records: 0 };
        }
        self.changed.notify_all();
        let mut upload = Upload { jobs: self, finished: false };
        let mut buffer = [0; 8192];
        // RFC 9112 §7.1. A final data byte is not a complete chunked body.
        // The public cursor also has to accept the trailers and ending CRLF.
        while !input.is_complete() {
            match input.read(&mut buffer) {
                Ok(0) if input.is_complete() => break,
                Ok(0) | Err(_) => return empty(400),
                Ok(n) => {
                    let lines = buffer[..n].iter().filter(|&&byte| byte == b'\n').count();
                    if lines != 0 {
                        self.state.lock().unwrap().records += lines;
                        self.changed.notify_all();
                    }
                }
            }
        }
        let done = upload.finish(Phase::Done);
        Response::from_string(200, done.line())
    }

    fn events(self: &Arc<Self>) -> Response {
        let jobs = self.clone();
        let mut response = Response::stream(200, None, move |body| {
            let deadline = Instant::now() + Duration::from_secs(EVENT_WINDOW_SECS);
            let mut seen = jobs.snapshot();
            loop {
                // The TCP writer sends each write as one chunk. No lock spans I/O.
                body.write(format!("data: {}\n", seen.line()).as_bytes())?;
                if seen.phase != Phase::Running { break; }
                let left = deadline.saturating_duration_since(Instant::now());
                if left.is_zero() { break; }
                let (state, _) = jobs.changed.wait_timeout_while(
                    jobs.state.lock().unwrap(), left, |current| *current == seen,
                ).unwrap();
                if *state == seen || state.generation != seen.generation { break; }
                seen = *state;
            }
            Ok(())
        });
        response.headers.push(("Content-Type".to_owned(), b"text/event-stream".to_vec()));
        response
    }
}

// Only the admitted POST owns this guard. Errors and early returns release
// admission, while losing an event reader leaves the upload untouched.
struct Upload<'a> {
    jobs: &'a Jobs,
    finished: bool,
}

impl Upload<'_> {
    fn finish(&mut self, phase: Phase) -> Status {
        let mut state = self.jobs.state.lock().unwrap();
        state.phase = phase;
        self.finished = true;
        self.jobs.changed.notify_all();
        *state
    }
}

impl Drop for Upload<'_> {
    fn drop(&mut self) {
        if !self.finished { self.finish(Phase::Aborted); }
    }
}
