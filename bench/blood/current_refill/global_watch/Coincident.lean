import Std

-- Relative nanoseconds. The caller supplies the measured intersection c.
-- Its per-path bound is necessary but cannot establish simultaneity.
structure Path where
  attempt : Nat
  exchange : Nat
  excess : Nat

def afterSaving (p : Path) (saving : Nat) : Int :=
  (p.attempt : Int) - saving

def earliest (value : Path → Int) (p : Path) : List Path → Int
  | [] => value p
  | q :: rest => min (value q) (earliest value p rest)

theorem lowerBound (value : Path → Int) (p : Path) (ps : List Path) (k : Int) :
    k ≤ earliest value p ps ↔ ∀ q ∈ p :: ps, k ≤ value q := by
  induction ps with
  | nil => simp [earliest]
  | cons q rest ih =>
    simp only [earliest, Int.le_min, ih, List.forall_mem_cons]
    exact and_left_comm

-- A common subtraction preserves the first sender, including all ties.
theorem shift (p : Path) (ps : List Path) (c : Nat) :
    earliest (fun q => afterSaving q c) p ps =
      earliest (fun q => q.attempt) p ps - c := by
  induction ps with
  | nil => rfl
  | cons q rest ih =>
    rw [earliest, earliest, ih]
    unfold afterSaving
    omega

theorem first (p q : Path) (ps : List Path) (c : Nat) :
    afterSaving q c = earliest (fun r => afterSaving r c) p ps ↔
      (q.attempt : Int) = earliest (fun r => r.attempt) p ps := by
  rw [shift]
  unfold afterSaving
  omega

theorem rescue (p : Path) (ps : List Path) (c : Nat)
    (late : 1000000000 ≤ earliest (fun q => q.attempt) p ps) :
    earliest (fun q => afterSaving q c) p ps < 1000000000 ↔
      c > (earliest (fun q => q.attempt) p ps - 1000000000).toNat := by
  rw [shift]
  omega

-- Even independently choosing each client's saving cannot do better
-- than deleting every exchange. No schedule after deletion is predicted.
theorem noRescue (p : Path) (ps : List Path) (saving : Path → Nat)
    (bound : ∀ q ∈ p :: ps, saving q ≤ q.exchange)
    (late : 1000000000 ≤ earliest (fun q => afterSaving q q.exchange) p ps) :
    1000000000 ≤ earliest (fun q => afterSaving q (saving q)) p ps := by
  rw [lowerBound] at late ⊢
  intro q h
  specialize late q h
  specialize bound q h
  unfold afterSaving at *
  omega

def paths : List Nat → Option (List Path)
  | [] => some []
  | t :: x :: w :: rest => (paths rest).map (⟨t, x, w⟩ :: ·)
  | _ => none

-- One row: c then eight triples of attempt, exchange and excess.
def grade (line : String) : IO String := do
  let fields := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
  let some (c :: ns) := fields.mapM String.toNat?
    | throw (IO.userError "expected natural nanoseconds")
  let some (p :: ps) := paths ns | throw (IO.userError "expected path triples")
  unless ps.length == 7 && (p :: ps).all (fun q => c ≤ q.exchange + q.excess) do
    throw (IO.userError "expected eight paths covering common time")
  let common := earliest (fun q => afterSaving q c) p ps
  let exchange := earliest (fun q => afterSaving q q.exchange) p ps
  let excess := earliest (fun q => afterSaving q q.excess) p ps
  return s!"{common} {exchange} {excess}"

def main : IO Unit := do
  let input ← IO.getStdin
  let mut rows := #[]
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    rows := rows.push (← grade line)
  if rows.isEmpty then throw (IO.userError "missing wave")
  for row in rows do IO.println row
