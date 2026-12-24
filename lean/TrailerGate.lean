import TrailerBytes
import TrailerSpec
import Outbound
import ResponseSections

namespace TrailerGate
open Chunks

-- No plan codes in the policy. Assume the origin has already excluded
-- switching and CONNECT, and classified the complete TE and Connection lists.
def eligible (status : Nat) (head nominated willing supplied : Bool) : Prop :=
  200 ≤ status ∧ status ≤ 599 ∧ status ≠ 204 ∧ status ≠ 205 ∧ status ≠ 304 ∧
  head = false ∧ nominated = true ∧ willing = true ∧ supplied = true

def gate (plan : Nat) (nominated willing supplied : Bool) : Bool :=
  plan == 3 && nominated && willing && supplied

private theorem content (p : Nat) : (p == 3) = decide (p = 3) := by
  by_cases h : p = 3
  · simp [h]
  · have off : (p == 3) = false := by simp [h]
    simp [off, h]

theorem unique (p r : Nat) (n w t : Bool) :
    trailerSpec p n w t r ↔ r = (gate p n w t).toNat := by
  cases n <;> cases w <;> cases t <;> by_cases h : p = 3 <;>
    simp [trailerSpec, gate, h, content] <;> omega

-- Entire Release CIL helper on canonical boolean arguments. ldc.i4.0
-- through ldc.i4.8 are followed by ceq, then three bitwise ANDs.
def cil (p : Nat) (n w t : Bool) : Option Bool := do
  let k ← TrailerBytes.cil[1]?
  guard (TrailerBytes.cil == [2,k,254,1,3,95,4,95,5,95,42])
  guard (22 ≤ k ∧ k ≤ 30)
  return (p == k - 22) && n && w && t

-- In the matched Blood IR, each false edge jumps to bb_1. Only the
-- three successful boolean branches following the plan test reach bb_8.
def blood (p : Nat) (n w t : Bool) : Bool :=
  if p = TrailerBytes.content then
    if n then (if w then t else false) else false
  else false

theorem cilAgreement (p : Nat) (n w t : Bool) : cil p n w t = some (gate p n w t) := by
  rfl

theorem bloodAgreement (p : Nat) (n w t : Bool) : blood p n w t = gate p n w t := by
  cases n <;> cases w <;> cases t <;> simp [blood, gate, TrailerBytes.content, content]

theorem selected (s size p : Nat) (head n w t : Bool)
    (plan : outboundSpec s size head p) :
    gate p n w t = true ↔ eligible s head n w t := by
  rw [(Outbound.unique _ _ _ _).mp plan]
  simp [gate, eligible, Outbound.policy]
  cases head <;> simp only [Bool.false_eq_true, false_or, true_or] <;> (repeat' split) <;> simp_all [and_assoc] <;> omega

theorem agreement (s size p r : Nat) (head n w t : Bool)
    (plan : outboundSpec s size head p) (native : trailerSpec p n w t r) :
    (r = 1 ↔ eligible s head n w t) ∧
    cil p n w t = some (decide (r = 1)) ∧ blood p n w t = decide (r = 1) := by
  rw [cilAgreement, bloodAgreement, (unique _ _ _ _ _).mp native, ← selected _ _ _ _ _ _ _ plan]
  cases gate p n w t <;> decide

-- Given a correctly built head with Transfer-Encoding: chunked and
-- no Content-Length, the method/status reader must actually take the
-- chunked path. No positive content size is required for this theorem.
theorem delivery (s p : Nat) (head n w : Bool) (hs ts : List TrailerPairs.Field)
    (body next : Bytes) (packets : List Bytes)
    (plan : outboundSpec s body.length head p)
    (enabled : trailerSpec p n w (!ts.isEmpty) 1)
    (wire : packets.flatten = TrailerPairs.write hs ++
      TrailerBody.frame (Writes.chunks [body]) (TrailerPairs.write ts ++ next)) :
    ts ≠ [] ∧ Wire.decide (Wire.responseRole head false s) .chunked .absent = .chunks ∧
    ResponseSections.receive ((Writes.chunks [body]).length + 1) [] packets =
      some (⟨ResponseSections.normalized hs, body, ResponseSections.normalized ts⟩, next) := by
  have ok := (agreement _ _ _ _ _ _ _ _ plan enabled).1.mp rfl
  obtain ⟨lo, _, h204, _, h304, rfl, _, _, present⟩ := ok
  refine ⟨by simpa using present, ?_, ?_⟩
  · simp [Wire.responseRole, Wire.decide, h204, h304, show s ≠ 101 by omega, show ¬s < 200 by omega]
  · simpa using ResponseSections.complete hs ts [body] next packets wire

#print axioms unique
#print axioms cilAgreement
#print axioms bloodAgreement
#print axioms selected
#print axioms agreement
#print axioms delivery
end TrailerGate
