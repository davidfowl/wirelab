//! Immutable endpoint declarations. The parser chooses the policy and the
//! handler together. No application code runs while headers are being read.
use super::{message::{self, HeaderNames}, request_body::Upload, HeaderSelection,
            Request, Reservation, Response, SelectedRequest};
use std::io::{self, Read};
use std::sync::atomic::AtomicUsize;

/// Decoded streaming input, borrowed for one callback. Read or drain it
/// to allow connection reuse. A framing failure overrides the response.
pub struct EndpointBody<'a>(&'a mut dyn Upload);

impl EndpointBody<'_> {
    pub fn drain(&mut self) -> io::Result<()> { self.0.finish() }
    pub fn content_length(&self) -> Option<usize> { self.0.length() }
    pub fn is_complete(&self) -> bool { self.0.ended() }
    pub fn trailers(&self) -> Option<&super::Fields> { self.0.fields() }
}

impl Read for EndpointBody<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.0.pull(dst) }
}

enum Action {
    Buffered(Box<dyn Fn(SelectedRequest<'_>) -> Response + Send + Sync>),
    Streaming(Box<dyn Fn(SelectedRequest<'_>, &mut EndpointBody<'_>) -> Response + Send + Sync>),
    NotFound,
}

pub(super) struct Endpoint {
    method: String,
    path: String,
    names: HeaderNames,
    limit: usize,
    slots: Option<AtomicUsize>,
    action: Action,
}

/// Match the method and parsed path exactly, excluding the query. Unmatched
/// requests return 404 and close if there is an unread body. Reuse one table
/// across connections to share its concurrency limits.
pub struct Endpoints {
    entries: Vec<Endpoint>,
    fallback: Endpoint,
    slots: Option<AtomicUsize>,
}

fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, "invalid or duplicate endpoint configuration")
}

impl Endpoints {
    pub fn new() -> Self {
        Self {
            entries: Vec::new(),
            fallback: Endpoint {
                method: String::new(), path: String::new(), names: HeaderNames::empty(),
                limit: message::MAX_BODY, slots: None, action: Action::NotFound,
            },
            slots: None,
        }
    }

    /// Cap active exchanges across all paths, including the fallback.
    pub fn max_concurrent(mut self, requests: usize) -> io::Result<Self> {
        if requests == 0 || self.slots.is_some() { return Err(invalid()); }
        self.slots = Some(AtomicUsize::new(requests));
        Ok(self)
    }

    /// Limit decoded bytes and optionally active exchanges on this endpoint.
    /// The listener's body limit always applies. All buffered handlers draw
    /// from its shared body budget, including while writing responses.
    pub fn buffered(self, method: &str, path: &str, names: &[&str], max_body_bytes: usize,
                    concurrent: Option<usize>, handler: impl Fn(SelectedRequest<'_>) -> Response + Send + Sync + 'static)
        -> io::Result<Self> {
        self.register(method, path, names, max_body_bytes, concurrent, Action::Buffered(Box::new(handler)))
    }

    /// As buffered, but read through the supplied cursor without reserving
    /// buffered bytes. Keep both concurrency permits through output.
    pub fn streaming(self, method: &str, path: &str, names: &[&str], max_body_bytes: usize,
                     concurrent: Option<usize>,
                     handler: impl Fn(SelectedRequest<'_>, &mut EndpointBody<'_>) -> Response + Send + Sync + 'static)
        -> io::Result<Self> {
        self.register(method, path, names, max_body_bytes, concurrent, Action::Streaming(Box::new(handler)))
    }

    fn register(mut self, method: &str, path: &str, names: &[&str], limit: usize,
                concurrent: Option<usize>, action: Action) -> io::Result<Self> {
        if method.is_empty() || method == "CONNECT" || !method.bytes().all(message::token)
            || path.contains('?') || !crate::target::origin(path)
            || method.len() + path.len() + "  HTTP/1.1\r\n".len() > message::LINE_WIRE
            || limit > message::MAX_BODY || concurrent == Some(0) { return Err(invalid()); }
        let index = self.lookup(method, path).err().ok_or_else(invalid)?;
        self.entries.insert(index, Endpoint {
            method: method.to_owned(), path: path.to_owned(), names: HeaderNames::new(names)?,
            limit, slots: concurrent.map(|count| AtomicUsize::new(count)), action,
        });
        Ok(self)
    }

    fn lookup(&self, method: &str, path: &str) -> Result<usize, usize> {
        self.entries.binary_search_by(|entry| (entry.method.as_str(), entry.path.as_str()).cmp(&(method, path)))
    }
}

pub(super) enum Capture<'a> {
    Full,
    Headers(&'a HeaderSelection),
    Routes(&'a Endpoints),
}

#[derive(Clone, Copy)]
pub(super) enum Matched<'a> {
    Full,
    Headers(&'a HeaderNames),
    Route(&'a Endpoints, &'a Endpoint),
}

impl<'a> Capture<'a> {
    pub(super) fn resolve(&self, method: &str, target: &str) -> Matched<'a> {
        match *self {
            Self::Full => Matched::Full,
            Self::Headers(plan) => Matched::Headers(plan.resolve(target)),
            Self::Routes(table) => {
                let endpoint = match table.lookup(method, message::request_path(target)) {
                    Ok(index) => &table.entries[index],
                    Err(_) => &table.fallback,
                };
                Matched::Route(table, endpoint)
            }
        }
    }
}

fn take(slots: &Option<AtomicUsize>) -> Option<Option<Reservation<'_>>> {
    let Some(available) = slots else { return Some(None); };
    Reservation::take(available, 1).map(Some)
}

impl<'a> Matched<'a> {
    pub(super) fn names(self) -> Option<&'a HeaderNames> {
        match self {
            Self::Full => None,
            Self::Headers(names) => Some(names),
            Self::Route(_, endpoint) => Some(&endpoint.names),
        }
    }

    pub(super) fn not_found(self) -> bool {
        matches!(self, Self::Route(_, endpoint) if matches!(endpoint.action, Action::NotFound))
    }

    pub(super) fn policy(self, buffer: bool, limit: usize) -> (bool, usize) {
        match self {
            Self::Route(_, endpoint) => (!matches!(endpoint.action, Action::Streaming(_)), limit.min(endpoint.limit)),
            _ => (buffer, limit),
        }
    }

    pub(super) fn admit(self) -> Option<(Option<Reservation<'a>>, Option<Reservation<'a>>)> {
        match self {
            Self::Route(table, endpoint) => Some((take(&endpoint.slots)?, take(&table.slots)?)),
            _ => Some((None, None)),
        }
    }

    pub(super) fn dispatch(self, request: Request, input: &mut dyn Upload) -> Option<Response> {
        let Self::Route(_, endpoint) = self else { return None; };
        let request = SelectedRequest::new(&endpoint.names, request);
        Some(match &endpoint.action {
            Action::Buffered(handler) => handler(request),
            Action::Streaming(handler) => handler(request, &mut EndpointBody(input)),
            Action::NotFound => Response::static_text(404, "Not found"),
        })
    }
}
