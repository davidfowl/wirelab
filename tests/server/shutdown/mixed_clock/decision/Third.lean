import Std

namespace Third

-- Joined writer 3 in the fixed-length probe. A throwing socket await
-- skips the final Check. Assume no later independent failure.
def joined (sent reached passed written : Bool) : Bool :=
  (reached == sent) && (!passed || reached) && (written == passed)

theorem exact (s r p w : Bool) :
    joined s r p w = true ↔
      (s, r, p, w) = (false, false, false, false) ∨
      (s, r, p, w) = (true, true, false, false) ∨
      (s, r, p, w) = (true, true, true, true) := by
  cases s <;> cases r <;> cases p <;> cases w <;> decide

-- Witnesses conditional on a successful socket await for writer 3.
-- Times are event ranks. Grace expiry, sampling and linked cancellation
-- are distinct. Only token cancellation can fail the check here.
structure Run where
  written2 : Nat
  socket3 : Nat
  check3 : Nat
  expiry : Nat
  sample : Nat
  cancel3 : Nat
  publish3 : Nat
  interrupt1 : Nat
  report3 : Nat
  eof3 : Nat
  bytes : Nat

def ordered (r : Run) : Bool := decide (
  r.written2 < r.socket3 ∧ r.socket3 < r.check3 ∧ r.check3 ≠ r.cancel3 ∧
  r.expiry < r.cancel3 ∧ r.expiry < r.sample ∧ r.expiry < r.interrupt1 ∧
  r.check3 < r.publish3 ∧ r.publish3 < r.report3 ∧ r.check3 < r.eof3)

-- Reader 1 stays blocked. After written 2 the client reads through EOF 3,
-- then takes the first queued line while expecting written 3.
def observed (r : Run) : Bool := decide (
  r.written2 < r.interrupt1 ∧ r.interrupt1 < r.publish3 ∧
  r.interrupt1 < r.report3 ∧ r.interrupt1 < r.eof3 ∧
  r.bytes = 16 * 1024 * 1024 ∧ r.sample < r.publish3)

def fits (r : Run) (written : Bool) : Bool :=
  ordered r && observed r && joined true true (decide (r.check3 < r.cancel3)) written

-- The same observation admits opposite task outcomes. Only the final
-- check moves between the two schedules. Even the EOF rank is unchanged.
def exampleRun (check : Nat) : Run :=
  { written2 := 1, socket3 := 2, check3 := check, expiry := 4, sample := 5,
    cancel3 := 6, interrupt1 := 7, eof3 := 9, publish3 := 10, report3 := 11,
    bytes := 16 * 1024 * 1024 }

theorem opposite :
    fits (exampleRun 8) false = true ∧ fits (exampleRun 3) true = true ∧
    (exampleRun 8).cancel3 < (exampleRun 8).check3 ∧
    (exampleRun 8).interrupt1 < (exampleRun 8).check3 ∧
    (exampleRun 3).check3 < (exampleRun 3).cancel3 ∧
    (exampleRun 3).cancel3 < (exampleRun 3).publish3 := by decide

-- A joined trace fixes the outcome without reconstructing event ranks.
theorem determined (s r p a b : Bool)
    (left : joined s r p a = true) (right : joined s r p b = true) : a = b := by
  simp [joined] at left right
  exact left.2.trans right.2.symm

end Third

-- lean --run Third.lean prints the accepted capture rows in argument order.
def main : IO Unit := do
  let bits := [false, true]
  for s in bits do
    for r in bits do
      for p in bits do
        for w in bits do
          if Third.joined s r p w then
            IO.println s!"{s.toNat}{r.toNat}{p.toNat}{w.toNat}"
