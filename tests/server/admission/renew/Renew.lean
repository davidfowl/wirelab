import Std

namespace Renew

-- One logical GET. The previous response was completely verified and
-- there is no other writer, pending response or pipelined request.
inductive Idle where
  | quiet | markedClosed | eof | data | error
  deriving DecidableEq

inductive Event where
  | discard | connect | submit | handled | verified | emptyEOF | failed
  deriving DecidableEq
open Event

-- 'handled' records server completion. The caller cannot observe it.
inductive Outcome where
  | lost | silent | success | otherFailure
  deriving DecidableEq

def finish : Outcome → List Event
  | .lost => [emptyEOF]
  | .silent => [handled, emptyEOF]
  | .success => [handled, verified]
  | .otherFailure => [failed]

def run (idle : Idle) (connected : Bool) (outcome : Outcome) : List Event :=
  match idle with
  | .quiet => submit :: finish outcome
  | .markedClosed | .eof =>
    [discard, connect] ++ (if connected then submit :: finish outcome else [failed])
  | .data | .error => [discard, failed]

-- The only permitted reconnection is before submission. Every outcome,
-- even a failure inside SendAsync before its first write, spends the call.
theorem once (i : Idle) (ok : Bool) (o : Outcome) :
    let events := run i ok o
    events.count submit ≤ 1 ∧ events.count connect ≤ 1 ∧
      (events.dropWhile (· != submit)).count connect = 0 := by
  cases i <;> cases ok <;> cases o <;> decide

theorem replace (i : Idle) (h : i = .markedClosed ∨ i = .eof) (o : Outcome) :
    run i true o = [discard, connect, submit] ++ finish o ∧
    run i false o = [discard, connect, failed] := by
  rcases h with rfl | rfl <;> exact ⟨rfl, rfl⟩

theorem terminal (i : Idle) (h : i = .data ∨ i = .error) (ok : Bool) (o : Outcome) :
    run i ok o = [discard, failed] := by
  rcases h with rfl | rfl <;> rfl

def visible (events : List Event) := events.filter (· != handled)

-- No bytes of the new response arrived. These two server histories still
-- differ on whether the GET was processed.
theorem ambiguous :
    let lost := run .quiet true .lost
    let silent := run .quiet true .silent
    visible lost = visible silent ∧ lost.count handled = 0 ∧ silent.count handled = 1 := by
  decide

-- Counterexample to restarting on an empty EOF. Counting verified replies
-- alone misses the duplicate even when the replacement succeeds.
theorem duplicate :
    let bad := run .quiet true .silent ++ run .eof true .success
    bad.count submit = 2 ∧ bad.count handled = 2 ∧ bad.count verified = 1 := by decide

#print axioms once
#print axioms replace
#print axioms terminal
#print axioms ambiguous
#print axioms duplicate
end Renew
