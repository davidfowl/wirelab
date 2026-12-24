import Selector
import Codings
import CodingBytes
namespace CodingIL
open Codings

def next (s : Nat) (t : Token) :=
  Selector.execute CodingBytes.code CodingBytes.token CodingBytes.cells s (column t) 0

theorem transition (s : State) (t : Token) :
    next (index s) t = some (index (step s t)) := by
  cases s <;> cases t <;> rfl

def run (s : Nat) : List Token → Option Nat
  | [] => some s
  | t :: ts => (next s t).bind fun n => run n ts

theorem simulate (s : State) (ts : List Token) :
    run (index s) ts = some (index (scan s ts)) := by
  induction ts generalizing s with
  | nil => rfl
  | cons t ts ih =>
    rw [run,transition]
    exact ih (step s t)

theorem compiledSpec (lines : List (List Token)) :
    run 0 lines.flatten = some (index (spec lines.flatten)) := by
  have h := simulate .start lines.flatten
  have e : scan .start lines.flatten = spec lines.flatten := by
    simpa using refine [] lines.flatten
  rw [e] at h
  exact h

theorem uniqueFinal (lines : List (List Token)) :
    run 0 lines.flatten = some 2 ↔
      lines.flatten.count .chunk = 1 ∧ lines.flatten.getLast? = some .chunk := by
  rw [compiledSpec,← ordered,← chunkIff]
  cases fields lines <;> decide
end CodingIL
#print axioms CodingIL.uniqueFinal
