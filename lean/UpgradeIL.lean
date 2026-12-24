import Selector
import Upgrade
import UpgradeBytes

namespace UpgradeIL
open Upgrade

def lookup (s : Nat) (hit : Bool) :=
  Selector.execute UpgradeBytes.code UpgradeBytes.token UpgradeBytes.cells s hit.toNat 0

theorem transition (s : State) (hit : Bool) :
    lookup (index s) hit = some (index (step s hit)) := by
  cases s <;> cases hit <;> rfl

def scan (s : Nat) : List Item → Option Nat
  | [] => some s
  | none :: xs => scan s xs
  | some b :: xs => (lookup s b).bind fun t => scan t xs

theorem folded (s : State) (xs : List Item) :
    scan (index s) xs = some (index (run step s xs)) := by
  induction xs generalizing s with
  | nil => rfl
  | cons item xs ih =>
    cases item with
    | none => exact ih s
    | some b =>
      rw [scan,transition,Option.some_bind]
      exact ih (step s b)

theorem offeredIff (lines : List (List Item)) :
    (scan 0 lines.flatten = some 1 ∨ scan 0 lines.flatten = some 3) ↔
    some true ∈ lines.flatten := by
  rw [← request]
  change (scan (index .noneYet) _ = some 1 ∨ scan (index .noneYet) _ = some 3) ↔ _
  rw [folded]
  cases run step .noneYet lines.flatten <;> simp [index,offered]

theorem singleIff (lines : List (List Item)) :
    scan 0 lines.flatten = some 1 ↔ values lines.flatten = [true] := by
  rw [← selection]
  change scan (index .noneYet) _ = some 1 ↔ _
  rw [folded]
  cases run step .noneYet lines.flatten <;> decide

#print axioms transition
#print axioms offeredIff
#print axioms singleIff
end UpgradeIL
