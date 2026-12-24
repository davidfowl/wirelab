import ServerHandoff
import ServerHandoffBytes

namespace ServerHandoffIL
open ServerHandoff

-- Boolean-only, forward-branch subset of ECMA-335. Argument loads require
-- a valid slot. Invalid stack shapes, opcodes and exhausted fuel return none.
def run (args : List Bool) : Nat → List Nat → List Bool → Option Bool
  | 0, _, _ => none
  | fuel+1, code, stack => do
    match code, stack with
    | 42 :: _, [v] => return v                            -- ret
    | 22 :: rest, _ => run args fuel rest (false :: stack) -- ldc.i4.0
    | 95 :: rest, a :: b :: xs => run args fuel rest ((a && b) :: xs)
    | 45 :: offset :: rest, v :: xs =>                    -- brtrue.s
      if offset ≥ 128 then none
      else run args fuel (if v then rest.drop offset else rest) xs
    | 14 :: i :: rest, _ => run args fuel rest ((← args[i]?) :: stack)
    | op :: rest, _ =>
      if 2 ≤ op && op ≤ 5 then run args fuel rest ((← args[op-2]?) :: stack)
      else none
    | _, _ => none

def execute (t g c e p a n o : Bool) : Option Bool :=
  run [t, g, c, e, p, a, n, o] ServerHandoffBytes.code.length ServerHandoffBytes.code []

def gate : Gate := fun t g c e p a n o => (execute t g c e p a n o).getD false

set_option maxHeartbeats 4000000 in
theorem complete (t g c e p a n o : Bool) :
    execute t g c e p a n o =
      some (!c && !e && !p && (if t then a else g && n && o)) := by
  cases t <;> cases g <;> cases c <;> cases e <;> cases p <;>
    cases a <;> cases n <;> cases o <;> decide

theorem agreement : Refines gate := by
  intro t g c e p a n o
  cases t <;> simp [gate, complete, and_assoc]

def owner := ServerHandoff.owner (gate := gate) agreement

#print axioms complete
#print axioms agreement
#print axioms owner
end ServerHandoffIL
