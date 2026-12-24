import Selector
import Invitation
import InvitationBytes
namespace InvitationIL
open Invitation

def next (s : Nat) (m : Member) :=
  Selector.execute InvitationBytes.code InvitationBytes.token InvitationBytes.cells s (column m) 0

theorem transition (s : State) (m : Member) :
    next (index s) m = some (index (step s m)) := by
  cases s <;> cases m <;> rfl

def run (s : Nat) : List Member → Option Nat
  | [] => some s
  | m :: ms => (next s m).bind fun n => run n ms

theorem refine (prior ms : List Member) :
    run (index (spec prior)) ms = some (index (spec (prior ++ ms))) := by
  induction ms generalizing prior with
  | nil => simp [run]
  | cons m ms ih =>
    rw [run,transition,extend]
    simp [ih]

theorem requestIff (lines : List (List Member)) :
    run 0 lines.flatten = some 1 ↔
      lines.flatten ≠ [] ∧ ∀ x ∈ lines.flatten, x = Member.bare := by
  have h := refine [] lines.flatten
  change run 0 lines.flatten = some (index (spec lines.flatten)) at h
  rw [h,← pending]
  cases spec lines.flatten <;> decide

theorem refuseIff (lines : List (List Member)) :
    run 0 lines.flatten = some 2 ↔ Member.other ∈ lines.flatten := by
  have h := refine [] lines.flatten
  change run 0 lines.flatten = some (index (spec lines.flatten)) at h
  rw [h]
  generalize lines.flatten = xs
  by_cases bad : Member.other ∈ xs <;> by_cases empty : xs = [] <;> simp_all [spec,index]
end InvitationIL
#print axioms InvitationIL.requestIff
#print axioms InvitationIL.refuseIff
