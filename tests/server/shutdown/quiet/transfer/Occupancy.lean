import Std

/- After stop closes admission, transfers can overlap across any number
of connections. Each transition moves one owner, including the gaps on
both sides of the worker table. The executable must still establish
these transitions and a current observation of the counter. -/
namespace Occupancy

structure Counts where
  waiting : Nat
  moving : Nat
  working : Nat
  retiring : Nat
  charged : Nat

def accounted (c : Counts) : Prop :=
  c.charged = c.waiting + c.moving + c.working + c.retiring

-- Local requirement: no live connection remains in any phase.
def empty (c : Counts) : Prop :=
  c.waiting = 0 ∧ c.moving = 0 ∧ c.working = 0 ∧ c.retiring = 0

-- Seat removal/publication and worker publication/removal happen
-- separately. Only final release changes the stored charge.
inductive Step : Counts → Counts → Prop where
  | take (s m w r n : Nat) : Step ⟨s+1,m,w,r,n⟩ ⟨s,m+1,w,r,n⟩
  | publish (s m w r n : Nat) : Step ⟨s,m+1,w,r,n⟩ ⟨s,m,w+1,r,n⟩
  | yieldSlot (s m w r n : Nat) : Step ⟨s,m,w+1,r,n⟩ ⟨s,m+1,w,r,n⟩
  | park (s m w r n : Nat) : Step ⟨s,m+1,w,r,n⟩ ⟨s+1,m,w,r,n⟩
  | finish (s m w r n : Nat) : Step ⟨s,m,w+1,r,n⟩ ⟨s,m,w,r+1,n⟩
  | dropSeat (s m w r n : Nat) : Step ⟨s+1,m,w,r,n+1⟩ ⟨s,m,w,r,n⟩
  | leave (s m w r n : Nat) : Step ⟨s,m,w,r+1,n+1⟩ ⟨s,m,w,r,n⟩

inductive History : Counts → Counts → Prop where
  | start (a : Counts) : History a a
  | next {a b c} : History a b → Step b c → History a c

theorem conserved {a b : Counts} (h : History a b) (initial : accounted a) :
    accounted b := by
  induction h with
  | start => exact initial
  | next _ step ih =>
    cases step <;> simp [accounted] at ih ⊢ <;> omega

-- Only the decision that there is no more work is covered here.
-- Expiry, deadlines and eventual completion require separate arguments.
theorem drained {a b : Counts} (h : History a b) (initial : accounted a) :
    (b.charged = 0 ∧ b.working = 0) ↔ empty b := by
  have cons := conserved h initial
  unfold accounted at cons
  unfold empty
  omega

-- An admitted upload can be absent from both tables at the same instant.
example : ∃ a b, accounted a ∧ History a b ∧ b.waiting = 0 ∧
    b.working = 0 ∧ ¬ empty b := by
  exact ⟨⟨1,0,0,0,1⟩, ⟨0,1,0,0,1⟩, rfl,
    .next (.start _) (.take 0 0 0 0 1), rfl, rfl, by simp [empty]⟩

end Occupancy
