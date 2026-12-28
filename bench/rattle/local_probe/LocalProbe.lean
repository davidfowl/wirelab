import Std

namespace LocalProbe

-- One enabled worker. At a trace cut there may be one outstanding
-- local take. A home-only wait can consume it without probing.
structure Event where
  probe : Bool
  borrowed : Bool
  took : Bool

def credit (e : Event) := !e.borrowed && e.took

def Valid : Bool → List Event → Prop
  | _, [] => True
  | available, e :: es =>
    (e.probe = true → available = true) ∧ Valid (credit e) es

theorem one_per_local (available : Bool) (es : List Event) (h : Valid available es) :
    (es.filter Event.probe).length ≤ (es.filter credit).length + available.toNat := by
  induction es generalizing available with
  | nil => simp
  | cons e rest ih =>
    simp only [Valid] at h
    have tail := ih (credit e) h.2
    have paid : e.probe.toNat ≤ available.toNat := by
      have take := h.1
      cases hp : e.probe <;> cases available <;> simp_all
    have head (f : Event → Bool) :
        ((e :: rest).filter f).length = (rest.filter f).length + (f e).toNat := by
      cases hf : f e <;> simp [hf]
    rw [head Event.probe, head credit]
    omega

theorem no_foreign (e next : Event) (rest : List Event) (available : Bool)
    (remote : e.borrowed = true) (h : Valid available (e :: next :: rest)) :
    next.probe = false := by
  simp [Valid, credit, remote] at h
  exact h.2.1

end LocalProbe
