#!/usr/bin/env bash
# From the repository root with env.sh sourced. Sum retained capacities
# and box layouts only. Excludes allocator metadata, temporary inputs and RSS.
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git archive 9e15a00 src/rattle/src | tar -C "$tmp" -xf -
src=$tmp/src/rattle/src
printf '\nfn main() { endpoints::capacity_probe() }\n' >> "$src/lib.rs"
cat >> "$src/endpoints.rs" <<'RS'

pub(super) fn capacity_probe() {
    use std::mem::size_of;
    for count in [1, 1000] {
        let mut table = Endpoints::new();
        for i in 0..count {
            table = table.fixed_text("GET", &format!("/{i}"), "Hello World!", 0, None).unwrap();
        }
        let slots = table.entries.capacity();
        let strings: usize = table.entries.iter().map(|e| e.method.capacity() + e.path.capacity()).sum();
        #[cfg(prepared)]
        let boxes: usize = table.entries.iter().map(|entry| {
            let Action::Fixed(reply) = &entry.action else { unreachable!() };
            let line = &reply.line[..reply.used as usize];
            assert_eq!(line, b"Content-Length: 12\r\n");
            std::mem::size_of_val(&**reply)
        }).sum();
        #[cfg(not(prepared))]
        let boxes = 0;
        let retained = slots * size_of::<Endpoint>() + strings + boxes;
        println!("{},{count},{slots},{},{},{},{},{strings},{boxes},{retained}",
            if cfg!(prepared) { "trial" } else { "base" }, size_of::<Action>(), size_of::<Endpoint>(),
            size_of::<Endpoints>(), size_of::<Response>());
    }
}
RS
echo 'build,routes,slots,action_bytes,entry_bytes,table_bytes,response_bytes,string_capacity,box_bytes,retained_heap_bytes'
rustc --edition=2024 -A warnings "$src/lib.rs" -o "$tmp/base"
"$tmp/base"
patch -s -d "$tmp" -p1 < "$dir/trial.patch"
rustc --edition=2024 -A warnings --cfg prepared "$src/lib.rs" -o "$tmp/trial"
"$tmp/trial"
