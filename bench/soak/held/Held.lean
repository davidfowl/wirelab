import Std

namespace Held

-- One wave, in nanoseconds on a shared monotonic clock. Replay supplies
-- the identities and pairs the timestamps. A pause means the client is
-- withholding the last byte. It says nothing about a server worker's state.
abbrev Span := Nat × Nat

def latest (stamp : Span → Nat) : List Span → Nat
  | [] => 0
  | x :: xs => max (stamp x) (latest stamp xs)

theorem latest_le (stamp : Span → Nat) (xs : List Span) (t : Nat) :
    latest stamp xs ≤ t ↔ ∀ x ∈ xs, stamp x ≤ t := by
  induction xs with
  | nil => simp [latest]
  | cons x xs ih => rw [latest, Nat.max_le, ih, List.forall_mem_cons]

-- Only two maxima are needed to check all 120 containments.
def check (pauses gets : List Span) : Bool :=
  let lastPause := latest Prod.fst pauses
  let lastGet := latest Prod.snd gets
  decide (pauses.length = 6 ∧ gets.length = 20) &&
    (pauses.all (fun p => decide (p.1 < p.2 ∧ lastGet ≤ p.2)) &&
     gets.all (fun g => decide (g.1 < g.2 ∧ lastPause ≤ g.1)))

theorem exactCoverage (pauses gets : List Span) :
    check pauses gets = true ↔
      (pauses.length = 6 ∧ gets.length = 20) ∧
      (∀ p ∈ pauses, p.1 < p.2) ∧ (∀ g ∈ gets, g.1 < g.2) ∧
      ∀ p ∈ pauses, ∀ g ∈ gets, p.1 ≤ g.1 ∧ g.2 ≤ p.2 := by
  simp only [check, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, latest_le]
  constructor
  · rintro ⟨size, hp, hg⟩
    exact ⟨size, fun p h => (hp p h).1, fun g h => (hg g h).1,
      fun p h g k => ⟨(hg g k).2 p h, (hp p h).2 g k⟩⟩
  · rintro ⟨size, hp, hg, cover⟩
    exact ⟨size, fun p h => ⟨hp p h, fun g k => (cover p h g k).2⟩,
      fun g k => ⟨hg g k, fun p h => (cover p h g k).1⟩⟩

def pairs : List Nat → Option (List Span)
  | [] => some []
  | [_] => none
  | a :: b :: tail => (pairs tail).map ((a, b) :: ·)

end Held

-- lean --run bench/soak/held/Held.lean 162 < waves.txt
-- One line per wave, six paused/resumed pairs then twenty entered/complete
-- pairs. Separate the 52 unsigned decimal timestamps with single spaces.
def main (args : List String) : IO Unit := do
  let [some count] := args.map String.toNat?
    | throw (IO.userError "expected wave count")
  if count == 0 then throw (IO.userError "expected at least one wave")
  let input ← IO.getStdin
  for i in [:count] do
    let line ← input.getLine
    let some spans := ((line.trim.splitOn " ").mapM String.toNat?).bind Held.pairs
      | throw (IO.userError s!"invalid timestamps in wave {i + 1}")
    unless Held.check (spans.take 6) (spans.drop 6) do
      throw (IO.userError s!"invalid count or coverage in wave {i + 1}")
  unless (← input.getLine).isEmpty do throw (IO.userError "extra wave")
  IO.println s!"{count} waves"
