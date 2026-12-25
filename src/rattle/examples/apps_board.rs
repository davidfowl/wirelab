//! Compare the validator and change the task under the same lock. Neither
//! reading the upload nor sending the response holds up another connection.
use super::{empty, method_not_allowed};
use http11::{Request, RequestBody, Response};
use std::io::Read;
use std::sync::Mutex;

const LIMIT: usize = 1024;

struct Task {
    text: Vec<u8>,
    tag: Vec<u8>,
}

#[derive(Default)]
struct State {
    tasks: [Option<Task>; 9],
    revision: u64,
}

#[derive(Default)]
pub struct Board(Mutex<State>);

enum Condition<'a> {
    Absent,
    Match(&'a [u8]),
    NoneMatch(&'a [u8]),
}

// Deliberately support only one condition, with a single strong tag or '*'
// (RFC 9110 §§8.8.3, 13.1.1–2). Never treat an unsupported list as absent.
fn condition(request: &Request) -> Option<Condition<'_>> {
    let mut found = Condition::Absent;
    for (name, value) in &request.headers {
        if name != "if-match" && name != "if-none-match" { continue; }
        if !matches!(found, Condition::Absent) { return None; }
        let tag = value.as_slice();
        if name == "if-match" && (tag == b"*" || matches!(request.method.as_str(), "GET" | "HEAD")) {
            return None;
        }
        if tag != b"*" {
            let opaque = tag.strip_prefix(b"\"")?.strip_suffix(b"\"")?;
            if opaque.iter().any(|&c| c < 33 || c == b'"' || c >= 127) { return None; }
        }
        found = if name == "if-match" { Condition::Match(tag) } else { Condition::NoneMatch(tag) };
    }
    Some(found)
}

fn tagged(mut response: Response, tag: &[u8]) -> Response {
    response.headers.push(("ETag".to_owned(), tag.to_vec()));
    response
}

impl Board {
    pub fn handle(&self, request: &Request, input: &mut RequestBody<'_>) -> Response {
        let Some(key) = request.path().strip_prefix("/tasks/") else { return empty(404) };
        let [digit @ b'1'..=b'9'] = key.as_bytes() else { return empty(404) };
        let index = usize::from(*digit - b'1');
        let method = request.method.as_str();
        if !matches!(method, "GET" | "HEAD" | "PUT" | "DELETE") {
            return method_not_allowed(b"GET, HEAD, PUT, DELETE");
        }
        let Some(condition) = condition(request) else { return empty(400) };
        let mut text = Vec::new();
        if method == "PUT" {
            if input.content_length().is_some_and(|n| n > LIMIT) { return empty(413); }
            // One extra byte distinguishes a full task from an oversized chunked upload.
            if input.take((LIMIT + 1) as u64).read_to_end(&mut text).is_err() { return empty(400); }
            if text.len() > LIMIT { return empty(413); }
            if text.is_empty() { return empty(400); }
        } else if input.drain().is_err() {
            return empty(400);
        }

        let mut state = self.0.lock().unwrap();
        let current = state.tasks[index].as_ref();
        if matches!(method, "GET" | "HEAD") {
            let Some(task) = current else { return empty(404) };
            match condition {
                Condition::NoneMatch(tag) if tag == b"*" || tag == task.tag => return tagged(empty(304), &task.tag),
                _ => {}
            }
            // The library suppresses the body on HEAD and preserves Content-Length.
            let mut response = Response::new(200, task.text.clone());
            response.headers.push(("Content-Type".to_owned(), b"text/plain".to_vec()));
            return tagged(response, &task.tag);
        }

        match condition {
            Condition::Absent => {
                // RFC 6585 §3. A 428 response must not be stored by a cache.
                let mut response = empty(428);
                response.headers.push(("Cache-Control".to_owned(), b"no-store".to_vec()));
                return response;
            }
            Condition::NoneMatch(b"*") if method == "PUT" => {
                if current.is_some() { return empty(412); }
            }
            Condition::Match(tag) => {
                if !current.is_some_and(|task| tag == task.tag) { return empty(412); }
            }
            _ => return empty(400),
        }
        if method == "DELETE" {
            state.tasks[index] = None;
            return empty(204);
        }
        let status = if current.is_none() { 201 } else { 204 };
        // Deletion never resets the sequence. Refuse a write rather than wrap.
        let Some(next) = state.revision.checked_add(1) else { return empty(503) };
        state.revision = next;
        let tag = format!(r#""{next}""#).into_bytes();
        let response = tagged(empty(status), &tag);
        state.tasks[index] = Some(Task { text, tag });
        response
    }
}
