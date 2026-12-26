import Std

namespace FirstCause

-- Normal exit only. Assume the join finished, pending records abandonment,
-- and the inspector resolved the checked field and constructor tokens.
-- The recognized CIL tail retains the original branch displacements.
def block (guard : Nat) : List Nat :=
  [7,123,guard,12,114,20,115,122,              -- pending, brfalse.s, throw ApplicationFailure
   7,123,45,32,7,123,19,13,22,19,14,18,13,40, -- failed or remaining > 0
   17,14,254,2,18,13,40,95,44,32,
   7,123,45,13,114,20,115,43,10,114,115,122,  -- broken selects IOException
   222,25]                                    -- leave.s

inductive Exit where
  | application | transport | success
  deriving DecidableEq

def policy (pending failed short broken : Bool) : Exit :=
  if pending then .application
  else if !failed && !short then .success
  else if broken then .transport else .application

-- Interpret the recognized branch and its inversion. This is a model of
-- these instruction shapes, not a semantics for the runtime or exceptions.
def run (code : List Nat) (pending failed short broken : Bool) : Option Exit :=
  let next := if failed || short then
                (if broken then Exit.transport else Exit.application)
              else Exit.success
  if code = block 44 then some (if !pending then next else .application)
  else if code = block 45 then some (if pending then next else .application)
  else none

def Correct (code : List Nat) : Prop :=
  ∀ p f s b : Bool, run code p f s b = some (policy p f s b)

theorem normal : Correct (block 44) := by
  intro p f s b
  cases p <;> cases f <;> cases s <;> cases b <;> decide

theorem reversed : ¬ Correct (block 45) := by
  intro h
  exact (by decide : run (block 45) true true false true ≠
    some (policy true true false true)) (h true true false true)

end FirstCause
