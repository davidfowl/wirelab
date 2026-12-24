import HandoffAdapter
import ConnectPolicy

-- Exercise the strict candidate after applying the optional exception.
-- A closing 1xx cannot be skipped, even if the next response grants a switch.
def main : IO Unit := do
  for code in [100:600] do
    for tunnel in [true, false] do
      for compat in [false, true] do
        let method := if tunnel then "connect" else "upgrade"
        let closing := ConnectPolicy.veto tunnel code true compat
        let grant := HandoffCandidate.gate tunnel code closing (code == 101)
                       (if code == 101 then 1 else 0) false
        let result := if grant then toString code else "failed"
        IO.println s!"{method} {compat.toNat} {code} {result}"
