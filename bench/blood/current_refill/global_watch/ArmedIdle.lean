import Std

def arm (grouped full : Bool) (count : Nat) : Bool :=
  grouped && full && decide (count = 0)

def notify (armed : Bool) (before count : Nat) : Bool :=
  armed && decide (before < count)

def pending (armed : Bool) (before count : Nat) : Bool :=
  armed && !notify armed before count

theorem suppress (grouped full : Bool) (count : Nat) :
    arm grouped full count = true ↔ grouped = true ∧ full = true ∧ count = 0 := by
  simp [arm, and_assoc]

def calls : Bool → List (Nat × Nat) → Nat
  | _, [] => 0
  | a, c :: cs => (if notify a c.1 c.2 then 1 else 0) + calls (pending a c.1 c.2) cs

-- A single snapshot, followed by any number of returns. Count requests
-- for a wake under the mutex, not post-lock calls or OS notifications.
theorem noGrowth (armed : Bool) (before after : Nat) (same : after ≤ before) :
    pending armed before after = armed ∧ notify armed before after = false := by
  simp [pending, notify, Nat.not_lt.mpr same]

theorem first (a grew rest : Bool) :
    (if a && grew then 1 else 0) + (if (a && !(a && grew)) && rest then 1 else 0) =
      (if a && (grew || rest) then 1 else 0) := by
  cases a <;> cases grew <;> cases rest <;> decide

theorem once (a : Bool) (counts : List (Nat × Nat)) :
    calls a counts = if a && counts.any (fun p => decide (p.1 < p.2)) then 1 else 0 := by
  induction counts generalizing a with
  | nil => simp [calls]
  | cons c cs ih =>
    rw [calls, ih]
    simp only [pending, notify, List.any_cons]
    exact first a (decide (c.1 < c.2)) (cs.any fun p => decide (p.1 < p.2))

def main : IO Unit := do
  for grouped in [false, true] do
    for full in [false, true] do
      for before in [0, 1, 2] do
        let a := arm grouped full before
        for prior in [0, 1, 2] do
          for after in [0, 1, 2] do
            IO.println s!"{grouped} {full} {before} {prior} {after} {a} {notify a prior after} {pending a prior after}"
