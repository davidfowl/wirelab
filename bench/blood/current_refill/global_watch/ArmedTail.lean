import Std

-- Absolute nanoseconds on one monotonic clock. The two EOFs are in
-- opposite directions. Neither branch after closeStart waits for the other.
structure Marks where
  start : Nat
  verifiedClosing : Nat
  readStart : Nat
  readEOF : Nat
  closeStart : Nat
  closeEnd : Nat
  serverEOF : Nat
  freed : Nat
  accepted : Nat
  received : Nat

def ordered (m : Marks) : Bool :=
  decide (m.start ≤ m.verifiedClosing ∧ m.verifiedClosing ≤ m.readStart ∧
    m.readStart ≤ m.readEOF ∧ m.readEOF ≤ m.closeStart ∧ m.closeStart ≤ m.closeEnd ∧
    m.closeStart ≤ m.serverEOF ∧ m.serverEOF ≤ m.freed ∧
    m.freed ≤ m.accepted ∧ m.accepted ≤ m.received)

def verdict (m : Marks) : String :=
  if m.serverEOF ≥ m.start + 1000000000 then "lateEOF"
  else if m.received ≥ m.start + 1000000000 then "lateReply"
  else "timely"

theorem decomposition (m : Marks) (h : ordered m = true) :
    m.received - m.start = (m.serverEOF - m.start) + (m.freed - m.serverEOF) +
      (m.accepted - m.freed) + (m.received - m.accepted) ∧
    (verdict m = "timely" ↔ m.received - m.start < 1000000000) ∧
    (m.received - m.start < 1000000000 ↔
      m.received - m.serverEOF < 1000000000 - (m.serverEOF - m.start)) := by
  simp only [ordered, decide_eq_true_eq] at h
  unfold verdict
  split
  · simp <;> omega
  · split <;> simp <;> omega

-- Hold everything through the observed EOF fixed. Even zero time for
-- the rest of the handoff cannot rescue a wait already late there.
theorem irrecoverable (m : Marks) (late : m.serverEOF ≥ m.start + 1000000000)
    (finish : Nat) (h : m.serverEOF ≤ finish) :
    verdict m = "lateEOF" ∧ finish - m.start ≥ 1000000000 := by
  simp [verdict, late]
  omega

example : ∃ m : Marks, ordered m = true ∧ m.closeStart < m.freed ∧ m.freed < m.closeEnd := by
  exact ⟨⟨0, 1, 2, 3, 4, 9, 5, 6, 7, 8⟩, by decide⟩

def grade (arg : String) : IO String := do
  let some [s, v, r, e, c, d, z, f, a, w] := (arg.splitOn ",").mapM String.toNat?
    | throw (IO.userError "expected ten natural nanosecond timestamps")
  let m : Marks := ⟨s, v, r, e, c, d, z, f, a, w⟩
  unless ordered m do throw (IO.userError "unordered tail marks")
  return verdict m

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "missing tail marks")
  let rows ← args.mapM grade
  for row in rows do IO.println row
