import Std

namespace RefillOrder

/-!
One full listener and one watcher. R releases a silent socket and A
admits a waiter. All arrivals are pending initially. No other changes
to occupancy or demand are allowed. This checks a supplied sequence
assuming complete, correctly ordered observations of successful events.
-/

-- Independent transition model indexed by free slots and queued clients.
-- Termination requires full occupancy with no outstanding demand.
inductive Run : Nat → Nat → List Char → Prop where
  | done : Run 0 0 []
  | retire : Run 1 (q+1) xs → Run 0 (q+1) ('R' :: xs)
  | admit : Run 0 q xs → Run 1 (q+1) ('A' :: xs)

-- In every prefix, vacancies stay in [0,1] and demand stays nonnegative.
theorem balance (run : Run free q xs) (k : Nat) :
    let r := (xs.take k).count 'R'
    let a := (xs.take k).count 'A'
    a ≤ free + r ∧ free + r ≤ a + 1 ∧ a ≤ q := by
  induction run generalizing k with
  | done => simp
  | retire _ ih | admit _ ih =>
    cases k with
    | zero => simp
    | succ k =>
      specialize ih k
      simp [List.count_cons] at ih ⊢
      omega

-- The executable recognizes whole pairs, without simulating the counters.
def check : Nat → List Char → Bool
  | 0, [] => true
  | n+1, 'R' :: 'A' :: xs => check n xs
  | _, _ => false

theorem correct (n : Nat) (xs : List Char) : check n xs = true ↔ Run 0 n xs := by
  induction n generalizing xs with
  | zero =>
    constructor
    · intro h
      cases xs with
      | nil => exact .done
      | cons _ _ => contradiction
    · intro h
      cases h
      rfl
  | succ n ih =>
    constructor
    · intro h
      unfold check at h
      split at h <;> try contradiction
      rename_i eq
      cases Nat.succ.inj eq
      exact .retire (.admit ((ih _).mp h))
    · intro h
      cases h with
      | retire tail =>
        cases tail with
        | admit rest => exact (ih _).mpr rest

-- Totals alone miss a second retirement against the same queue.
example :
    let xs := "RRAA".toList
    xs.count 'R' = 2 ∧ xs.count 'A' = 2 ∧ check 2 xs = false ∧
    check 2 "RARA".toList = true := by decide

def replay : List String → IO Unit
  | [] => pure ()
  | arrivals :: events :: rest => do
    let some n := arrivals.toNat? | throw (IO.userError "expected arrival count")
    unless check n events.toList do
      throw (IO.userError s!"invalid refill order for {n} arrivals")
    replay rest
  | _ => throw (IO.userError "expected arrival count and event string")

end RefillOrder

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "expected arrival count and event string")
  RefillOrder.replay args
