import Std

namespace SlotStart

-- #231. Error identifiers stand for exception identity. One instruction
-- per slot. A setup fault is already complete when the async call returns.
inductive Step where
  | ready
  | before (error : Nat)
  | setup (error : Nat)
  | aggregate (error : Nat)

inductive Event where
  | wait (slot : Nat)
  | accept (slot : Nat)
  | faulted (slot error : Nat)
  | observe (slot error : Nat)
  | whenAll
  | publish (go : Bool)
  | joined (slot : Nat)
  | rethrow (error : Nat)
  deriving DecidableEq

-- A joined task has settled. Assume fair resumption and that a worker
-- released with false exits without throwing. Joins record observation
-- order, not the scheduler's order of completion.
def abortAll (prior error : Nat) : List Event :=
  [.publish false] ++ (List.range prior).map Event.joined ++ [.rethrow error]

def start (gated : Bool) (i : Nat) : List Step → List Event
  | [] => if gated then [.whenAll, .publish true] else [.whenAll]
  | .ready :: tail =>
    (if gated then Event.wait i else Event.accept i) :: start gated (i + 1) tail
  | .before e :: _ => if gated then abortAll i e else [.rethrow e]
  | .aggregate e :: _ => .whenAll :: (if gated then abortAll i e else [.rethrow e])
  | .setup e :: tail => .faulted i e ::
      (if gated then .observe i e :: abortAll i e else start false (i + 1) tail)

-- The ungated comparison permits an immediate accept before
-- the next launch. Accept means entering AcceptAsync with a queued client.
theorem prefixTrace (gated : Bool) (i n : Nat) (tail : List Step) :
    start gated i (List.replicate n .ready ++ tail) =
      (List.range' i n).map (if gated then Event.wait else Event.accept) ++
      start gated (i + n) tail := by
  induction n generalizing i with
  | zero => simp
  | succ n ih =>
    cases gated <;> simp [List.replicate_succ, List.range', start, ih, Nat.add_assoc,
      Nat.add_comm, Nat.add_left_comm]

-- No later launches. The failed index either has no task or has an
-- observed fault. Every earlier worker is joined before the same error
-- escapes. The trace ends at rethrow, or publication on success.
theorem failure (n e : Nat) (inside : Bool) (tail : List Step) :
    let bad := if inside then Step.setup e else Step.before e
    let trace := start true 0 (List.replicate n .ready ++ bad :: tail)
    trace = (List.range n).map Event.wait ++
      (if inside then [Event.faulted n e, .observe n e] else []) ++
      [.publish false] ++ (List.range n).map Event.joined ++ [.rethrow e] ∧
    ∀ slot, Event.accept slot ∉ trace := by
  cases inside <;> simp [prefixTrace, List.range_eq_range', start, abortAll]

theorem success (n : Nat) :
    start true 0 (List.replicate n .ready) =
      (List.range n).map Event.wait ++ [.whenAll, .publish true] := by
  simpa [List.range_eq_range', start] using prefixTrace true 0 n []

-- The aggregate itself can fail after every slot has reached the gate.
-- For each possible held slot, split the trace at its join. There is no
-- return of the error in the prefix observable while that slot is held.
theorem aggregateFailure (n e i : Nat) (hi : i < n) :
    let trace := start true 0 (List.replicate n .ready ++ [.aggregate e])
    (∀ slot, Event.accept slot ∉ trace) ∧
    ∃ pre post, trace = pre ++ [.joined i] ++ post ++ [.rethrow e] ∧
      Event.rethrow e ∉ pre := by
  obtain ⟨l, r, split⟩ := List.mem_iff_append.mp (List.mem_range.mpr hi)
  constructor
  · simp [prefixTrace, start, abortAll]
  · refine ⟨(List.range n).map Event.wait ++ [.whenAll, .publish false] ++
             l.map Event.joined, r.map Event.joined, ?_, ?_⟩
    · simp [prefixTrace, start, abortAll, List.range_eq_range', List.append_assoc]
      simpa [List.range_eq_range', List.append_assoc] using
        congrArg (fun xs => xs.map Event.joined ++ [.rethrow e]) split
    · simp

-- Without the barrier a returned faulted task allows later launches.
-- Stop at the aggregate wait, before any external test cleanup.
example : start false 0 [.ready, .setup 42, .ready] =
    [.accept 0, .faulted 1 42, .accept 2, .whenAll] := by decide

-- A later exception cannot undo the first accept.
example : start false 0 [.ready, .before 42] = [.accept 0, .rethrow 42] := by decide

#print axioms failure
#print axioms success
#print axioms aggregateFailure
end SlotStart
