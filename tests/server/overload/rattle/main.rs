#![forbid(unsafe_code)]
mod pressure;
use pressure::{Limits, Pressure};

fn main() {
    let input = std::io::stdin();
    let mut line = String::new();
    while input.read_line(&mut line).unwrap() != 0 {
        let mut fields = [0u32; 8];
        let mut count = 0;
        for word in line.split_ascii_whitespace() {
            fields[count] = word.parse::<u32>().unwrap();
            count += 1;
        }
        assert_eq!(count, 8);
        let limits = Limits {
            low: fields[0], drain: fields[1], refuse: fields[2], recovery: fields[3],
        };
        let state = Pressure { mode: fields[4], cool: fields[5] };
        match state.sample(&limits, fields[6], fields[7]) {
            Some(next) => println!("{} {}", next.mode, next.cool),
            None => println!("invalid"),
        }
        line.clear();
    }
}
