import Std

-- A read must get its value from this use of the slot. An instruction
-- that throws cannot be relied on to have completed its store.
namespace Slot

inductive Use where | other | read | write
  deriving DecidableEq

structure Row where
  pc : Nat
  op : Use
  normal : List Nat
  fault : List Nat

-- Reachable without completing a store since the slot changed owners.
inductive Unwritten (rows : List Row) (fresh : List Nat) : Nat → Prop where
  | entry {p} : p ∈ fresh → Unwritten rows fresh p
  | step {r p} : r ∈ rows → Unwritten rows fresh r.pc →
      r.op ≠ .write → p ∈ r.normal → Unwritten rows fresh p
  | fault {r p} : r ∈ rows → Unwritten rows fresh r.pc →
      p ∈ r.fault → Unwritten rows fresh p

-- The extractor proposes where an existing value may be needed. Lean
-- checks closure along every ordinary and exceptional predecessor.
def valid (need : Nat → Bool) (r : Row) : Bool :=
  need r.pc ||
    (r.op != .read && (r.op == .write || r.normal.all (fun p => !need p)) &&
     r.fault.all (fun p => !need p))

def checked (rows : List Row) (fresh : List Nat) (need : Nat → Bool) : Bool :=
  fresh.all (fun p => !need p) && rows.all (valid need)

theorem noStaleRead {rows : List Row} {fresh : List Nat} {need : Nat → Bool}
    (ok : checked rows fresh need = true) {r : Row}
    (here : r ∈ rows) (path : Unwritten rows fresh r.pc) : r.op ≠ .read := by
  simp only [checked, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true] at ok
  have step (x : Row) (mem : x ∈ rows) (dead : need x.pc = false) :
      x.op ≠ .read ∧ (x.op = .write ∨ ∀ p ∈ x.normal, need p = false) ∧
      ∀ p ∈ x.fault, need p = false := by
    have h := ok.2 x mem
    simp only [valid, dead, Bool.false_or] at h
    simpa [List.all_eq_true, and_assoc] using h
  have dead : ∀ p, Unwritten rows fresh p → need p = false := by
    intro p walk
    induction walk with
    | entry h => simpa using ok.1 _ h
    | step mem _ noWrite edge ih =>
      exact ((step _ mem ih).2.1.resolve_left noWrite) _ edge
    | fault mem _ edge ih => exact (step _ mem ih).2.2 _ edge
  exact (step _ here (dead _ path)).1

-- A successful store supplies the next read. A faulting store cannot.
private def atRead (p : Nat) := p == 1
#guard checked [⟨0, .write, [1], []⟩, ⟨1, .read, [], []⟩] [0] atRead
#guard !checked [⟨0, .write, [], [1]⟩, ⟨1, .read, [], []⟩] [0] atRead
#guard !checked [⟨0, .write, [1], []⟩, ⟨1, .read, [], []⟩] [0, 1] atRead
end Slot
