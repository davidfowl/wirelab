import GateBytes
import Expect
import Selector

namespace GateIL
open Expect

def column : Event → Nat
  | .grant => 0
  | .hint => 1
  | .terminal => 2

def execute (sent : Bool) (e : Event) :=
  Selector.execute GateBytes.code GateBytes.token GateBytes.table
    (if sent then 1 else 0) (column e) 0

theorem lookup (sent : Bool) (e : Event) :
    execute sent e = some (code (decideStep sent e)) := by
  cases sent <;> cases e <;> rfl

-- Explicit driver with a distinct error result for an unrecognized CIL
-- instruction or an out-of-range action. Assumes classified response events.
def run (sent : Bool) : List Event → Option Nat
  | [] => some 0
  | e :: es =>
    match execute sent e with
    | some 0 => run sent es
    | some 1 => (run true es).map (1 + ·)
    | some 2 => some 0
    | _ => none

theorem simulation (xs : List Event) (sent : Bool) :
    run sent xs = some (emissions sent xs) := by
  induction xs generalizing sent with
  | nil => rfl
  | cons e es ih =>
    rw [run, lookup, emissions]
    cases decideStep sent e <;> simp [code, ih]

theorem releaseIff (xs : List Event) :
    run false xs = some 1 ↔ permitted xs := by
  rw [simulation, Option.some.injEq]
  exact ⟨sound xs, complete xs⟩

theorem atMostOnce (xs : List Event) :
    ∃ n, run false xs = some n ∧ n ≤ 1 :=
  ⟨_, simulation xs false, safe xs⟩

end GateIL
#print axioms GateIL.lookup
#print axioms GateIL.releaseIff
#print axioms GateIL.atMostOnce
