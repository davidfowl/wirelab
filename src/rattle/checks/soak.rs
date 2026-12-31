// Mixed traffic and recovery checks for bench/soak/run.py (#250).
use http11::{ExchangeOutcome, Request, RequestBodyBudget, Response, Server, ServerMetrics, ServerOptions,
             ShutdownResult};
use std::io;
use std::sync::Arc;
use std::time::Duration;

fn download(size: usize) -> Response {
    // RFC 9112 §6.3. Supply the exact length even for the empty download.
    // A single block serves every write, including the stalled-reader case.
    Response::stream(200, Some(size), move |body| {
        let mut block = [0u8; 16_384];
        let mut at = 0;
        while at < size {
            let take = block.len().min(size - at);
            for (i, byte) in block[..take].iter_mut().enumerate() {
                *byte = ((at + i) % 251) as u8;
            }
            body.write(&block[..take])?;
            at += take;
        }
        Ok(())
    })
}

fn handle(request: Request, budget: &RequestBodyBudget) -> Response {
    let path = request.path();
    if path == "/free" {
        return Response::text(200, &budget.available().to_string());
    }
    if path == "/sum" {
        let mut sum = 0u32;
        for &byte in &request.body {
            sum = sum.wrapping_mul(31).wrapping_add(u32::from(byte));
        }
        return Response::text(200, &format!("{} {sum}", request.body.len()));
    }
    if let Some(size) = path.strip_prefix("/bytes/").and_then(|s| s.parse::<usize>().ok()) {
        return download(size);
    }
    // Preserve the leading '?' in each unique marker. /settle has no query.
    Response::text(200, &request.target[path.len()..])
}

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let port = args.next().and_then(|s| s.parse::<u16>().ok()).ok_or(io::ErrorKind::InvalidInput)?;
    let workers: usize = args.next().and_then(|s| s.parse().ok()).ok_or(io::ErrorKind::InvalidInput)?;
    let capacity = args.next().and_then(|s| s.parse().ok()).ok_or(io::ErrorKind::InvalidInput)?;
    // The historical three-argument workload leaves room for parked peers.
    let (max_connections, flag) = match args.next() {
        Some(value) if value != "--outcomes" =>
            (value.parse().map_err(|_| io::ErrorKind::InvalidInput)?, args.next()),
        flag => (workers.max(512), flag),
    };
    if args.next().is_some() { return Err(io::ErrorKind::InvalidInput.into()); }
    let metrics = match flag.as_deref() {
        Some("--outcomes") => Some(Arc::new(ServerMetrics::new())),
        None => None,
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };

    let budget = RequestBodyBudget::new(capacity);
    let brief = Duration::from_secs(2);
    let mut options = ServerOptions {
        workers, max_connections, max_body_bytes: 4 << 20, body_budget: Some(budget.clone()),
        header_timeout: brief, body_timeout: brief, write_timeout: brief,
        ..ServerOptions::default()
    };
    if let Some(counts) = &metrics {
        options.observer = Some(counts.clone());
    }
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?.graceful(brief)?;
    let control = server.shutdown_handle();
    std::thread::scope(|scope| {
        let serving = scope.spawn(|| server.serve(|request| handle(request, &budget)));
        let read = io::copy(&mut io::stdin(), &mut io::sink());
        control.stop()?;
        read?;
        match serving.join().unwrap()? {
            ShutdownResult::Drained => {
                // #10. Read the final totals only after all workers have joined.
                if let Some(counts) = &metrics {
                    for outcome in ExchangeOutcome::ALL {
                        println!("total {outcome:?} {}", counts.count(outcome));
                    }
                }
                println!("stopped");
            }
            ShutdownResult::TimedOut => return Err(io::ErrorKind::TimedOut.into()),
        }
        Ok(())
    })
}
