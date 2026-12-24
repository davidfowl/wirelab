import HandoffAdapter

-- The probe nominates one matching layer on the Upgrade path and on
-- every 101. A non-switching 1xx is followed by a successful final head.
def main : IO Unit := do
  for code in [100:600] do
    for tunnel in [true, false] do
      let method := if tunnel then "connect" else "upgrade"
      let final := if code / 100 == 1 && code != 101 then
          (if tunnel then 200 else 101)
        else code
      let nominated := !tunnel || final == 101
      let state := if nominated then 1 else 0
      let grant := HandoffCandidate.gate tunnel final false nominated state false
      let result := if grant then toString final else "failed"
      IO.println s!"status.{method}.{code} {result}"
