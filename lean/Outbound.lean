import OutboundSpec
import Policy

namespace Outbound

-- Application contract for a buffered final response, excluding handoffs.
-- Reject invalid handler output even when HEAD would hide the content.
def policy (status size : Nat) (head : Bool) : Nat :=
  if status < 200 ∨ 600 ≤ status ∨
      (size ≠ 0 ∧ (status = 204 ∨ status = 205 ∨ status = 304)) then 0
  else if status = 204 ∨ status = 304 then 1
  else if head ∨ status = 205 then 2
  else 3

set_option maxHeartbeats 2000000

-- Translate every ensures clause. Both directions matter. A specification
-- permitting a second outcome on any input breaks this theorem.
theorem unique (s n result : Nat) (h : Bool) :
    outboundSpec s n h result ↔ result = policy s n h := by
  have intervals : s < 200 ∨ (200 ≤ s ∧ s < 204) ∨ s = 204 ∨ s = 205 ∨
      (205 < s ∧ s < 304) ∨ s = 304 ∨ (304 < s ∧ s ≤ 599) ∨ 599 < s := by omega
  rcases intervals with a | ⟨a,b⟩ | rfl | rfl | ⟨a,b⟩ | rfl | ⟨a,b⟩ | a <;>
    cases h <;> cases n <;>
    simp (disch := omega) [outboundSpec, policy] <;> (repeat' split) <;> omega

-- Input starts after the response head. The existing reader uses the
-- correlated method and status before looking at the declared length.
def receive (s n : Nat) (h : Bool) (plan : Nat) (wire : List UInt8) : Option (List UInt8) :=
  let field := if plan ≥ 2 then Wire.Length.valid else .absent
  match Wire.decide (Wire.responseRole h false s) .absent field with
  | .empty => some wire
  | .fixed => if n ≤ wire.length then some (wire.drop n) else none
  | _ => none

def send (plan : Nat) (body rest : List UInt8) : List UInt8 :=
  if plan = 3 then body ++ rest else rest

theorem suffix (s : Nat) (h : Bool) (body rest : List UInt8) (p : Nat)
    (selected : p = policy s body.length h) (accepted : p ≠ 0) :
    receive s body.length h p (send p body rest) = some rest := by
  unfold policy at selected
  repeat' split at selected
  · contradiction
  · subst p
    simp [receive, send, Wire.responseRole, Wire.decide, show s ≠ 101 by omega]
    rcases (by assumption : s = 204 ∨ s = 304) with rfl | rfl <;> simp [Wire.decide]
  · subst p
    rcases (by assumption : h = true ∨ s = 205) with rfl | rfl
    · simp [receive, send, Wire.responseRole, Wire.decide, show s ≠ 101 by omega]
    · have zero : body.length = 0 := by omega
      cases h <;> simp [receive, send, Wire.responseRole, Wire.decide, zero]
  · subst p
    have method : h = false := by cases h <;> simp_all
    simp [receive, send, Wire.responseRole, Wire.decide, method,
      show s ≠ 101 by omega, show ¬ s < 200 by omega, show s ≠ 204 by omega,
      show s ≠ 304 by omega]

#print axioms unique
#print axioms suffix
end Outbound
