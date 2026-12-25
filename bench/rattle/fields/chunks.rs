// Alternate entry point for the exchange helper in writer.rs.
// Keep these untimed checks out of both measured programs.
fn main() {
    let server = ServerProtocol::new(ServerOptions::default()).unwrap();
    let mut wire = Vec::new();
    let mut cases = 0usize;
    for n in [4096, 8189] {
        let mut data = vec![b'x'; n];
        for i in (8..n).step_by(16) {
            data[i] = 9;
            exchange(&server, &data, &mut wire, true);
            data[i] = 127;
            exchange(&server, &data, &mut wire, false);
            data[i] = b'x';
            cases += 2;
        }
    }
    // The three bytes in "X: " leave 8,189 of the 8,192 field bytes.
    exchange(&server, &vec![b'x'; 8190], &mut wire, false);
    println!("{cases} block marker checks and one field cap check passed");
}
