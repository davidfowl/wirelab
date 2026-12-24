-- Single-use upload policy. The transport closes on timeout or a final
-- response. No timeout fallback to sending and no automatic replay.
namespace Expect
def limit : Nat := 16
inductive Event where
  | grant | hint | terminal
  deriving DecidableEq, Repr

def classify (s : Nat) : Event :=
  if s = 100 then .grant
  else if 102 ≤ s ∧ s < 200 then .hint else .terminal

theorem grantOnly (s : Nat) : classify s = .grant ↔ s = 100 := by
  unfold classify
  split <;> simp_all
  split <;> simp_all

inductive Action where
  | wait | send | stop
  deriving DecidableEq, Repr

def decideStep (sent : Bool) (event : Event) : Action :=
  match event with
  | .terminal => .stop
  | .hint => .wait
  | .grant => if sent then .wait else .send

def emissions (sent : Bool) : List Event → Nat
  | [] => 0
  | e :: es =>
    match decideStep sent e with
    | .stop => 0
    | .send => 1 + emissions true es
    | .wait => emissions sent es

-- Independent spec. The first non-hint in the finite trace controls release.
def permitted (xs : List Event) : Prop :=
  ∃ before after, xs = before ++ .grant :: after ∧ ∀ x ∈ before, x = Event.hint

theorem once (xs : List Event) : emissions true xs = 0 := by
  induction xs with
  | nil => rfl
  | cons e es ih => cases e <;> simp [emissions,decideStep,ih]

theorem safe (xs : List Event) : emissions false xs ≤ 1 := by
  induction xs with
  | nil => simp [emissions]
  | cons e es ih => cases e <;> simp [emissions,decideStep,once,ih]

theorem sound (xs : List Event) (h : emissions false xs = 1) : permitted xs := by
  induction xs with
  | nil => contradiction
  | cons e es ih =>
    cases e with
    | terminal => contradiction
    | grant => exact ⟨[], es, rfl, by simp⟩
    | hint =>
      obtain ⟨a,b,eq,all⟩ := ih h
      exact ⟨.hint :: a,b,by simp [eq], by simp only [List.forall_mem_cons]; exact ⟨trivial, all⟩⟩

theorem complete (xs : List Event) (h : permitted xs) : emissions false xs = 1 := by
  obtain ⟨a,b,rfl,all⟩ := h
  induction a with
  | nil => simp [emissions,decideStep,once]
  | cons x a ih =>
    simp only [List.forall_mem_cons] at all
    rw [all.1]
    exact ih all.2

def code : Action → Nat
  | .wait => 0
  | .send => 1
  | .stop => 2
end Expect

#print axioms Expect.sound
#print axioms Expect.complete
#print axioms Expect.safe
