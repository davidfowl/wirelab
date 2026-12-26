import Std

namespace Segment

-- One sequential producer. All clock samples are monotonic, in the same
-- units as the absolute deadline. sent means the entire segment including
-- framing was accepted by the transport. Failure cannot retract visible bytes.
structure Write where
  bytes : Nat
  start : Nat
  finish : Nat
  cancelledBefore : Bool := false
  cancelledAfter : Bool := false
  sent : Bool := true

structure State where
  remaining : Option Nat
  failed : Bool := false
  deriving DecidableEq

def entry (deadline : Nat) (s : State) (w : Write) : Bool :=
  !s.failed && w.start < deadline && !w.cancelledBefore &&
    s.remaining.all (fun left => w.bytes ≤ left)

-- Empty calls do no I/O, so only entry is sampled. No assumption that a
-- cancellation arriving after the last sample can be seen at return.
def accepted (deadline : Nat) (s : State) (w : Write) : Bool :=
  entry deadline s w &&
    (w.bytes == 0 || (w.sent && w.finish < deadline && !w.cancelledAfter))

def step (deadline : Nat) (s : State) (w : Write) : State :=
  if accepted deadline s w then
    { remaining := s.remaining.map (· - w.bytes) }
  else { s with failed := true }

theorem success (d : Nat) (s : State) (w : Write) :
    accepted d s w = true ↔
      s.failed = false ∧ w.start < d ∧ w.cancelledBefore = false ∧
      (∀ n, s.remaining = some n → w.bytes ≤ n) ∧
      (w.bytes ≠ 0 → w.sent = true ∧ w.finish < d ∧ w.cancelledAfter = false) := by
  by_cases hn : w.bytes = 0 <;> cases h : s.remaining <;>
    simp [accepted, entry, h, hn, Option.all, and_assoc]

theorem failure (d : Nat) (s : State) (w : Write) :
    accepted d s w = false ↔
      s.failed = true ∨ d ≤ w.start ∨ w.cancelledBefore = true ∨
      (∃ n, s.remaining = some n ∧ n < w.bytes) ∨
      (w.bytes ≠ 0 ∧ (w.sent = false ∨ d ≤ w.finish ∨ w.cancelledAfter = true)) := by
  by_cases hn : w.bytes = 0 <;> cases h : s.remaining <;>
    simp [accepted, entry, h, hn, Option.all, Classical.or_iff_not_imp_left]

-- Debit only the payload, even when a known-length stream uses chunks.
theorem debit (d n : Nat) (s : State) (w : Write)
    (fixed : s.remaining = some n) (ok : accepted d s w = true) :
    w.bytes ≤ n ∧ (step d s w).remaining = some (n - w.bytes) ∧
    n = w.bytes + (n - w.bytes) := by
  have fits := (success d s w).mp ok |>.2.2.2.1 n fixed
  exact ⟨fits, by simp [step, ok, fixed], by omega⟩

theorem sticky (d : Nat) (s : State) (w : Write) (rest : List Write)
    (bad : accepted d s w = false) :
    rest.foldl (step d) (step d s w) = { s with failed := true } := by
  simp only [step, bad, Bool.false_eq_true, ↓reduceIte]
  induction rest with
  | nil => rfl
  | cons a tail ih =>
    rw [List.foldl_cons]
    have stop : step d { s with failed := true } a = { s with failed := true } := by
      simp [step, accepted, entry]
    rw [stop, ih]

-- One tick per byte after the response head. The generated chunk is
-- "3" + CRLF + three payload bytes + CRLF. No terminal chunk is included.
def three (start : Nat) (chunked : Bool) : Write :=
  { bytes := 3, start, finish := start + (if chunked then 8 else 3) }

theorem boundary (start : Nat) (chunked : Bool) :
    let w := three start chunked
    let s : State := { remaining := if chunked then none else some 3 }
    accepted (w.finish + 1) s w = true ∧
    accepted w.finish s w = false ∧ accepted (w.finish - 1) s w = false := by
  cases chunked <;> simp [three, accepted, entry, Option.all] <;> omega

-- An entry-only callback can signal success at equality. Checking time
-- after the producer returns still refuses completion but cannot undo the
-- producer's observation. Both decisions use the very same deadline.
theorem completionOnly :
    let d := 108
    let w := three 100 true
    let s : State := { remaining := some 3 }
    entry d s w = true ∧ w.sent = true ∧ w.finish = d ∧
    accepted d s w = false ∧ ∀ final : Nat, w.finish ≤ final → ¬ final < d := by
  simp [three, accepted, entry, Option.all]

#print axioms success
#print axioms failure
#print axioms debit
#print axioms sticky
#print axioms boundary
#print axioms completionOnly
end Segment
