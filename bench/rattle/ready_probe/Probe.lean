import Std

namespace ReadyProbe

-- #375. Each completed wait can be a quick check or an ordinary wait.
-- A guest token is counted only after owner-side generation validation.
structure Step where
  quick : Bool
  guest : Bool

def Allowed : Bool → List Step → Prop
  | _, [] => True
  | earned, first :: rest =>
    (first.quick = true → earned = true) ∧ Allowed first.guest rest

def count (flag : Step → Bool) (steps : List Step) := (steps.filter flag).length

-- A trace cut at a boundary can start with at most one earlier credit.
theorem bounded (earned : Bool) (steps : List Step) (h : Allowed earned steps) :
    count Step.quick steps ≤ count Step.guest steps + earned.toNat := by
  induction steps generalizing earned with
  | nil => simp [count]
  | cons x xs ih =>
    rcases x with ⟨q, g⟩
    simp only [Allowed] at h
    have tail := ih g h.2
    unfold count at *
    cases earned <;> cases g <;> cases q <;> simp_all <;> omega

theorem empty (step next : Step) (rest : List Step) (earned : Bool)
    (miss : step.guest = false) (h : Allowed earned (step :: next :: rest)) :
    next.quick = false := by
  simp [Allowed, miss] at h
  exact h.2.1

end ReadyProbe
