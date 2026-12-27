import Std

namespace Dispatch

abbrev Span := Nat × Nat

-- A store serializes copies made while holding the same mutex.
def Serial (lo : Nat) : List Span → Bool
  | [] => true
  | (a,b) :: xs => decide (lo ≤ a ∧ a ≤ b) && Serial b xs

def covered (start stop : Nat) : List Span → Nat
  | [] => 0
  | (a,b) :: xs => (min stop b - max start a) + covered start stop xs

-- No double counting, even when the probe starts or ends inside a copy.
theorem budget (start stop lo : Nat) (xs : List Span)
    (h : Serial lo xs = true) :
    covered start stop xs ≤ stop - max start lo := by
  induction xs generalizing lo with
  | nil => simp [covered]
  | cons x xs ih =>
    obtain ⟨a,b⟩ := x
    simp only [Serial, Bool.and_eq_true, decide_eq_true_eq] at h
    have rest := ih b h.2
    simp only [covered]
    omega

-- The client may see the response before send returns.
theorem completion (sending sent checked : Nat)
    (ordered : sending ≤ sent) (seen : sending ≤ checked) :
    (min sent checked - sending) + (checked - sent) = checked - sending := by
  omega

def pairs : List Nat → Option (List Span)
  | [] => some []
  | [_] => none
  | a :: b :: rest => ((a,b) :: ·) <$> pairs rest

end Dispatch

open Dispatch

def main (args : List String) : IO Unit := do
  for line in args do
    let some (start :: stop :: rest) := (line.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected start,stop and copy intervals")
    let some xs := pairs rest | throw (IO.userError "unpaired copy times")
    unless start ≤ stop && Serial 0 xs do throw (IO.userError "unordered window")
    IO.println (covered start stop xs)
