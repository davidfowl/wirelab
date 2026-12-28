import Std

-- Attempt and verification are monotonic, transmit and receive realtime.
-- Assume the same offset throughout each exchange, in nanoseconds.
def ordered (a t r v o : Nat) : Prop := a + o ≤ t ∧ t ≤ r ∧ r ≤ v + o

def valid (a t r v lo hi : Nat) : Bool :=
  decide (lo ≤ hi ∧ a + hi ≤ t ∧ t ≤ r ∧ r ≤ v + lo)

theorem both (a t r v lo hi : Nat) :
    valid a t r v lo hi = true ↔ lo ≤ hi ∧ ordered a t r v lo ∧ ordered a t r v hi := by
  simp only [valid, decide_eq_true_eq, ordered]
  omega

theorem bracket (a t r v lo hi o : Nat)
    (low : ordered a t r v lo) (high : ordered a t r v hi)
    (inside : lo ≤ o ∧ o ≤ hi) : ordered a t r v o := by
  unfold ordered at *
  omega

theorem splitRound (a t r v o : Nat) (h : ordered a t r v o) :
    a ≤ v ∧ r - t ≤ v - a ∧
    v - a = (t - (a + o)) + (r - t) + (v + o - r) ∧
    (t - (a + o)) + (v + o - r) = (v - a) - (r - t) := by
  unfold ordered at h
  omega

theorem cancelOffset (a t r v x y : Nat)
    (hx : ordered a t r v x) (hy : ordered a t r v y) :
    (t - (a + x)) + (v + x - r) = (t - (a + y)) + (v + y - r) := by
  rw [(splitRound a t r v x hx).2.2.2, (splitRound a t r v y hy).2.2.2]

-- One serial path of (saving, turnaround) pairs. Hold all other time
-- fixed. Signed subtraction also covers paths starting before the waiter.
theorem budget (elapsed : Int) (path : List (Nat × Nat))
    (bounded : ∀ p ∈ path, p.1 ≤ p.2) :
    elapsed - (path.map Prod.snd).sum ≤ elapsed - (path.map Prod.fst).sum ∧
    (elapsed - (path.map Prod.fst).sum < 1000000000 →
     elapsed - (path.map Prod.snd).sum < 1000000000) := by
  have total : (path.map Prod.fst).sum ≤ (path.map Prod.snd).sum := by
    induction path with
    | nil => exact Nat.le_refl _
    | cons p ps ih =>
      rw [List.forall_mem_cons] at bounded
      exact Nat.add_le_add bounded.1 (ih bounded.2)
  omega

-- Check the entire wave before writing any rows. No clipping of clocks.
def grade (line : String) : IO String := do
  let fields := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
  let some [a, t, r, v, lo, hi] := fields.mapM String.toNat?
    | throw (IO.userError "expected six natural nanosecond fields")
  unless valid a t r v lo hi do
    throw (IO.userError "inconsistent kernel round")
  return s!"{r - t} {(v - a) - (r - t)}"

def main : IO Unit := do
  let input ← IO.getStdin
  let mut rows := #[]
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    rows := rows.push (← grade line)
  unless rows.size == 329 do throw (IO.userError "expected 329 rounds")
  for row in rows do IO.println row
