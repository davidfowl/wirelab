import Std

-- A probe permits a single call to guarded accept_some, not an
-- unconditional accept. In particular, deferred never cancels backoff.
def probe (was crowded handed retiring stopping : Bool) (rearm now : Nat)
    (deferred ahead : Bool) : Bool :=
  was && !crowded && !handed && !retiring && !stopping &&
    decide (rearm ≤ now) && (deferred || !ahead)

theorem exactGate (was crowded handed retiring stopping : Bool)
    (rearm now : Nat) (deferred ahead : Bool) :
    probe was crowded handed retiring stopping rearm now deferred ahead = true ↔
    was = true ∧ crowded = false ∧ handed = false ∧ retiring = false ∧
    stopping = false ∧ rearm ≤ now ∧ (ahead = true → deferred = true) := by
  cases ahead <;> simp [probe, and_assoc]

theorem paidDelay (start now : Nat) :
    probe true false false false false (start + 1000000) now true true = true ↔
      now - start ≥ 1000000 := by
  rw [exactGate]
  simp
  omega

-- After a successful inline fill the new deadline can be earlier, and
-- time spent accepting must not be added to the remaining sleep.
theorem refresh (oldNext newNext oldNow newNow : Nat)
    (h : newNext ≤ oldNext) (t : oldNow ≤ newNow) :
    newNext - newNow ≤ oldNext - oldNow := by omega

def main : IO Unit := do
  let bits := [false,true]
  for was in bits do
    for crowded in bits do
      for handed in bits do
        for retiring in bits do
          for stopping in bits do
            for rearm in [999999,1000000,1000001] do
              for deferred in bits do
                for ahead in bits do
                  let yes := probe was crowded handed retiring stopping rearm 1000000 deferred ahead
                  let row := [was.toNat, crowded.toNat, handed.toNat, retiring.toNat,
                              stopping.toNat, rearm, 1000000, deferred.toNat, ahead.toNat, yes.toNat]
                  IO.println (String.intercalate " " (row.map toString))
