#[cfg(feature = "contracts")]
use upgrade as upgrade_table;
#[cfg(not(feature = "contracts"))]
mod upgrade_table;
// Rattle Rust dialect. Keep I/O separate from field and framing decisions.
mod literal_table;
mod capability;
mod date;
mod http_date;
mod date_gate_table;
mod client;
mod handoff;
#[cfg(feature = "contracts")]
use grant as gate;
#[cfg(not(feature = "contracts"))]
mod gate;
mod guard;
#[cfg(feature = "contracts")]
use chain as coding_table;
#[cfg(not(feature = "contracts"))]
mod coding_table;
mod codings;
mod extensions;
mod expectations;
mod invitation_table;
mod message;
mod phase;
mod method_table;
mod conditions;
mod ranges;
mod range_gate_table;
mod tag_table;
mod condition_table;
mod version_table;
#[cfg(feature = "contracts")]
use lines as line_table;
#[cfg(not(feature = "contracts"))]
mod line_table;
mod extension_table;
mod policy;
mod target;
mod fixture;
mod fixture_server;
use fixture::field_block;

fn print_policy() {
    use policy::{Mode, Role, Transfer, Length};
    for r in [Role::Request, Role::Response, Role::NoBody, Role::Handoff] {
        for t in [Transfer::Absent, Transfer::Chunked, Transfer::Other, Transfer::Invalid] {
            for l in [Length::Absent, Length::Valid, Length::Invalid] {
                let name = match policy::select(r,t,l) {
                    Mode::Empty => "Empty", Mode::Fixed => "Fixed", Mode::Chunks => "Chunks",
                    Mode::Eof => "Eof", Mode::Switch => "Switch", Mode::Reject => "Reject",
                };
                println!("{}",name);
            }
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.get(1).is_some_and(|s| s=="request") {
        if client::request_once(&args[1..]).is_none() { std::process::exit(1); }
        return;
    }
    if args.len() == 2 && args[1] == "policy" { print_policy(); return; }
    if args.get(1).is_some_and(|s| s=="range") {
        if args.len()!=5 || client::get_range(&args[2],&args[3],&args[4]).is_none() { std::process::exit(1); }
        return;
    }
    if args.len() == 3 && (args[1] == "upload" || args[1] == "trailers") {
        if client::upload(&args[2],args[1] == "trailers").is_none() { std::process::exit(1); }
        return;
    }
    if args.len() == 4 && args[1] == "handoff" {
        if handoff::client(&args[2], &args[3]).is_none() { std::process::exit(1); }
        return;
    }
    let download = args.len() == 2 && args[1] == "download";
    let fields = if args.len() > 2 && args[1] == "pipeline-sections" {
        client::Fields::Both
    } else if args.len() > 2 && args[1] == "pipeline-fields" {
        client::Fields::Headers
    } else {
        client::Fields::None
    };
    let pipeline = !matches!(fields, client::Fields::None) || (args.len() > 2 && args[1] == "pipeline");
    if pipeline || download || (args.len() > 2 && args[1] == "exchange") {
        let methods = [String::from("GET")];
        if client::exchange(if download { &methods } else { &args[2..] }, download, pipeline, fields).is_none() {
            std::process::exit(1);
        }
        return;
    }
    if args.len() == 3 && args[1] == "probe" {
        client::probe(&args[2]).unwrap();
        return;
    }
    fixture_server::listen().unwrap();
}
