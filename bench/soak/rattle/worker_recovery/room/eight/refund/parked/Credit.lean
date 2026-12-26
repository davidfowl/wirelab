-- Rattle lib.rs Reservation and room.rs Slot/Guest upload transfer.
-- Project one atomic counter, assuming no wrap or unrelated updates. The
-- resumed head must reconstruct the same buffered charge (size or chunk
-- limit), on the same budget, with exactly one Drop per grant. We do not
-- prove ownership, routing, cancellation or progress of the Rust code.
structure Credit where
  free : Nat
  live : Nat
  parked : Nat

def take (s : Credit) (n : Nat) : Option Credit :=
  if n ≤ s.free then some ⟨s.free - n, s.live + n, s.parked⟩ else none

def keep (s : Credit) (n : Nat) : Credit :=
  ⟨s.free, s.live - n, s.parked + n⟩

def resume (s : Credit) (n : Nat) : Credit :=
  ⟨s.free, s.live + n, s.parked - n⟩

def finish (s : Credit) (n : Nat) : Credit :=
  let r := resume s n
  ⟨r.free + n, r.live - n, r.parked⟩

theorem transfer (s : Credit) (n : Nat) (h : n ≤ s.live) :
    (keep s n).free = s.free ∧
    (keep s n).live + (keep s n).parked = s.live + s.parked ∧
    resume (keep s n) n = s := by
  cases s
  simp [keep, resume] at *
  omega

theorem refused (a b : Nat) : take ⟨0, a, b⟩ 1 = none := by rfl

-- x may be either charge. The other y stays held until its own refund.
theorem refundOrder (x y : Nat) :
    finish ⟨0, 0, x + y⟩ x = ⟨x, 0, y⟩ ∧
    finish (finish ⟨0, 0, x + y⟩ x) y = ⟨x + y, 0, 0⟩ := by
  simp [finish, resume]
  omega

def readings (f c : Nat) : Option (List Nat) := do
  let start : Credit := ⟨f + c, 0, 0⟩
  let fixed := keep (← take start f) f
  let both := keep (← take fixed c) c
  let after := (take both 1).getD both
  let x := finish after f
  let y := finish after c
  return [start.free, fixed.free, both.free, after.free,
          x.free, (finish x c).free, y.free, (finish y f).free]

theorem exactReadings (f c : Nat) :
    readings f c = some [f + c, c, 0, 0, f, f + c, c, f + c] := by
  simp [readings, take, keep, finish, resume, Nat.le_add_right, Nat.add_sub_cancel_left, Nat.add_comm c f]

def main (args : List String) : IO Unit := do
  let [a, b] := args | throw (IO.userError "expected fixed size and chunk limit")
  let some out := (do readings (← a.toNat?) (← b.toNat?))
    | throw (IO.userError "invalid charge")
  IO.println (String.intercalate " " (out.map toString))
