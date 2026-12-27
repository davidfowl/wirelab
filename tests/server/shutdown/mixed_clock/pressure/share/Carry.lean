import Std

namespace Carry

-- The reader consumes exactly one line between two observations.
-- Other writers may append at any time. No other reader removes bytes.
def possible (before consumed after : Nat) : Prop :=
  ∃ appended : Nat, before + appended = consumed + after

theorem ceiling (before consumed after : Nat) :
    possible before consumed after ↔ before ≤ consumed + after := by
  unfold possible
  constructor
  · rintro ⟨n, h⟩
    omega
  · intro h
    exact ⟨consumed + after - before, by omega⟩

-- The two snapshots in reverse row 5 force the count, not the line
-- identities or the server outcome. Equal lengths can hide the order.
example (n : Nat) (h : 38 + n = "written 2\n".utf8ByteSize + 28) : n = 0 := by
  have size : "written 2\n".utf8ByteSize = 10 := by decide
  omega

theorem excess (before consumed after : Nat) (h : consumed + after < before) :
    ¬ possible before consumed after := by
  rw [ceiling]
  omega

end Carry

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [before, after] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected two pipe samples")
    IO.println (decide (before ≤ "written 2\n".utf8ByteSize + after))
