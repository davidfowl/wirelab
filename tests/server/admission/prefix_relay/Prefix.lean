import Std

namespace PrefixRelay

-- #167. Project each upstream stream onto the bytes of the second request.
-- The first request is already committed to the original connection. Assume
-- successful, ordered writes. EOF here is observed before any second-request
-- write. There is no replay after trying to write that request.
abbrev Bytes := List UInt8

structure Delivery where
  old : Bytes
  fresh : Bytes
  deriving DecidableEq, Repr

inductive History
  | heldUntilEOF
  | forwardedOnLive
  deriving DecidableEq, Repr

-- The two actions taken when the suffix arrives. Only the held case
-- still owns a copy of the prefix for forwarding.
def route (h : History) (p s : Bytes) : Delivery :=
  match h with
  | .heldUntilEOF => ⟨[], p ++ s⟩
  | .forwardedOnLive => ⟨p ++ s, []⟩

-- Constraints from earlier events, independent of how the suffix is routed.
-- EOF forbids extending the old stream. A forwarded prefix cannot be erased.
def compatible (h : History) (p : Bytes) (d : Delivery) : Prop :=
  match h with
  | .heldUntilEOF => d.old = []
  | .forwardedOnLive => ∃ tail, d.old = p ++ tail

def intact (request : Bytes) (d : Delivery) : Prop :=
  d.old = request ∨ d.fresh = request

-- Ordered equality is stronger than equality of total byte counts.
def conserved (request : Bytes) (d : Delivery) : Prop :=
  d.old ++ d.fresh = request

theorem safe (h : History) (p s : Bytes) :
    let d := route h p s
    compatible h p d ∧ conserved (p ++ s) d ∧ intact (p ++ s) d := by
  cases h <;> simp [compatible, route, conserved, intact]

theorem firstUnchanged (h : History) (first p s : Bytes) :
    let d := route h p s
    (first ++ d.old) ++ d.fresh = first ++ (p ++ s) := by
  simp only [List.append_assoc]
  exact congrArg (fun rest => first ++ rest) (safe h p s).2.1

-- Quantify over arbitrary byte strings on both connections. No choice of
-- partition, duplication or partial retry can satisfy all three constraints
-- except the specified delivery. The suffix may even be empty here.
theorem unique (h : History) (p s : Bytes) (hp : p ≠ []) (d : Delivery)
    (earlier : compatible h p d) (budget : conserved (p ++ s) d)
    (whole : intact (p ++ s) d) : d = route h p s := by
  obtain ⟨old, fresh⟩ := d
  cases h with
  | heldUntilEOF =>
    change old = [] at earlier
    subst old
    change [] ++ fresh = p ++ s at budget
    exact congrArg (fun xs => Delivery.mk [] xs) budget
  | forwardedOnLive =>
    change ∃ tail, old = p ++ tail at earlier
    obtain ⟨tail, rfl⟩ := earlier
    change (p ++ tail) ++ fresh = p ++ s at budget
    change p ++ tail = p ++ s ∨ fresh = p ++ s at whole
    rcases whole with complete | misplaced
    · rw [complete] at budget
      have empty : fresh = [] := by simpa using budget
      simp [route, complete, empty]
    · rw [misplaced] at budget
      have empty : p ++ tail = [] := List.append_cancel_right budget
      exact False.elim (hp (List.append_eq_nil_iff.mp empty).1)

-- Exactly one destination gets the whole second request.
theorem exclusive (h : History) (p s : Bytes) (hp : p ≠ []) :
    let d := route h p s
    (d.old = p ++ s ↔ d.fresh ≠ p ++ s) := by
  cases h <;> simp [route, hp]

-- The tempting split satisfies even ordered concatenation and preserves
-- the previously forwarded prefix. Neither peer can parse a whole request.
theorem splitFails (p s : Bytes) (hp : p ≠ []) (hs : s ≠ []) :
    let d : Delivery := ⟨p, s⟩
    compatible .forwardedOnLive p d ∧ conserved (p ++ s) d ∧
    d.old.length + d.fresh.length = (p ++ s).length ∧ ¬ intact (p ++ s) d := by
  refine ⟨⟨[], (List.append_nil p).symm⟩, rfl, (List.length_append).symm, ?_⟩
  change ¬ (p = p ++ s ∨ s = p ++ s)
  simp [hp, hs]

-- ASCII G followed by the rest of one GET. Replacing intact delivery
-- with concatenation alone would accept the last example.
private def g : Bytes := [71]
private def rest : Bytes := "ET / HTTP/1.1\r\nHost: example.org\r\n\r\n".toUTF8.data.toList

example : (route .heldUntilEOF g rest).fresh = g ++ rest := by decide
example : (route .forwardedOnLive g rest).old = g ++ rest := by decide
example : conserved (g ++ rest) ⟨g, rest⟩ ∧ ¬ intact (g ++ rest) ⟨g, rest⟩ := by
  unfold conserved intact
  decide

#print axioms safe
#print axioms firstUnchanged
#print axioms unique
#print axioms exclusive
#print axioms splitFails
end PrefixRelay
