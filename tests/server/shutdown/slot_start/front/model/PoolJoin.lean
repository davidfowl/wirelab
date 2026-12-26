import Std

namespace PoolJoin

-- #234. Each index denotes a distinct parked, single-use ValueTask.
-- Error numbers stand for exception identities. Order is by slot index,
-- independent of completion order.
inductive Exit where
  | ok
  | cancel (id : Nat)
  | fault (id : Nat)
  deriving DecidableEq

-- Specification. Look at the head first. A cancellation wins only when
-- there is no fault anywhere in the tail.
def expected : List Exit → Exit
  | [] => .ok
  | .ok :: xs => expected xs
  | .fault e :: _ => .fault e
  | .cancel c :: xs =>
    match expected xs with
    | .fault e => .fault e
    | _ => .cancel c

-- The implementation scans forward, replacing a saved cancellation
-- only when it encounters a fault.
def save : Exit → Exit → Exit
  | .ok, next => next
  | .cancel _, .fault e => .fault e
  | prior, _ => prior

-- A trace entry means the owner consumed that await, including a throw.
-- The early-return control stops on the first unsuccessful await.
def drain (early : Bool) (i : Nat) (prior : Exit) : List Exit → List Nat × Exit
  | [] => ([], prior)
  | x :: xs =>
    if early && x != .ok then ([i], save prior x)
    else
      let rest := drain early (i + 1) (save prior x) xs
      (i :: rest.1, rest.2)

theorem complete (xs : List Exit) (i : Nat) (prior : Exit) :
    drain false i prior xs = (List.range' i xs.length, save prior (expected xs)) := by
  induction xs generalizing i prior with
  | nil => cases prior <;> rfl
  | cons x xs ih =>
    simp [drain, ih, List.range']
    cases prior <;> cases x <;> simp only [expected] <;> cases expected xs <;> rfl

structure Result where
  caller : List Nat
  joiner : List Nat
  outcome : Exit

-- On rejection, the caller still owns the parked prefix. Any immediately
-- faulted setup task has already been observed outside that prefix.
def launch (slots : Array Exit) : Option (Nat × Nat) → Result
  | none =>
    let r := drain false 0 .ok slots.toList
    ⟨[], r.1, r.2⟩
  | some (n, error) =>
    let r := drain false 0 .ok (slots.toList.take n)
    ⟨r.1, [], .fault error⟩

theorem published (slots : Array Exit) :
    launch slots none = ⟨[], List.range slots.size, expected slots.toList⟩ := by
  simp [launch, complete, List.range_eq_range', save]

theorem rejected (slots : Array Exit) (n e : Nat) (h : n ≤ slots.size) :
    launch slots (some (n, e)) = ⟨List.range n, [], .fault e⟩ := by
  simp [launch, complete, List.range_eq_range', Nat.min_eq_left h]

theorem exactlyOnce (slots : Array Exit) (choice : Option (Nat × Nat)) :
    let r := launch slots choice
    let seen := r.caller ++ r.joiner
    seen.Nodup ∧ ∀ i, i ∈ seen ↔ i < (choice.map Prod.fst).getD slots.size ∧ i < slots.size := by
  cases choice with
  | none => simp [published, List.nodup_range]
  | some p =>
    obtain ⟨n, e⟩ := p
    simp [launch, complete, ← List.range_eq_range', List.nodup_range, Nat.lt_min]

-- Early return loses both the second consumption and the fault.
example : drain true 0 .ok [.cancel 2, .fault 9] = ([0], .cancel 2) := by decide
example : drain false 0 .ok [.cancel 2, .fault 9] = ([0, 1], .fault 9) := by decide

-- Assume every worker settles and each await observes its own result.
-- The aggregate takes ownership before publication. No failure may split
-- those steps. CIL refinement, scheduling, aliasing and pooling are trusted.
#print axioms published
#print axioms rejected
#print axioms exactlyOnce
end PoolJoin
