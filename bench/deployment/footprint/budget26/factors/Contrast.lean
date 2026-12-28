import Std

namespace Contrast

inductive Factor where
  | app | library | budget
  deriving DecidableEq
open Factor

abbrev Settings := Factor → Bool
abbrev Cost := Settings → Int
def off : Settings := fun _ => false
def on : Settings := fun _ => true

def enable (s : Settings) (i : Factor) : Settings :=
  fun j => if j = i then true else s j

-- A factor still off changes exactly one coordinate.
theorem isolated (s : Settings) (i j : Factor) (fresh : s i = false) :
    enable s i j ≠ s j ↔ j = i := by
  by_cases h : j = i <;> simp [enable, h, fresh]

-- Marginal cost assigned to q when the order is i, j, k.
def gain (c : Cost) (i j k q : Factor) : Int :=
  let x := enable off i
  let y := enable x j
  if q = i then c x - c off
  else if q = j then c y - c x
  else c (enable y k) - c y

-- Each new factor is still off. The three single changes telescope,
-- even if two or more factors interact.
theorem path (c : Cost) (i j k : Factor) (ij : i ≠ j) (ik : i ≠ k) (jk : j ≠ k) :
    enable off i j = false ∧ enable (enable off i) j k = false ∧
    gain c i j k app + gain c i j k library + gain c i j k budget = c on - c off := by
  have last : enable (enable (enable off i) j) k = on := by
    funext q
    cases i <;> cases j <;> cases k <;> try contradiction
    all_goals cases q <;> rfl
  unfold gain
  dsimp only
  rw [last]
  cases i <;> cases j <;> cases k <;> try contradiction
  all_goals simp [enable, off] <;> omega

-- Six times the mean marginal cost. Keeping the signed numerator avoids
-- rounding, including when one of the settings reduces cost.
def numerator (c : Cost) (q : Factor) : Int :=
  gain c app library budget q + gain c app budget library q +
  gain c library app budget q + gain c library budget app q +
  gain c budget app library q + gain c budget library app q

theorem total (c : Cost) :
    numerator c app + numerator c library + numerator c budget = 6 * (c on - c off) := by
  have h₁ := (path c app library budget (by decide) (by decide) (by decide)).2.2
  have h₂ := (path c app budget library (by decide) (by decide) (by decide)).2.2
  have h₃ := (path c library app budget (by decide) (by decide) (by decide)).2.2
  have h₄ := (path c library budget app (by decide) (by decide) (by decide)).2.2
  have h₅ := (path c budget app library (by decide) (by decide) (by decide)).2.2
  have h₆ := (path c budget library app (by decide) (by decide) (by decide)).2.2
  unfold numerator
  omega

end Contrast

open Contrast Factor

-- Input in binary order 000 through 111, budget in the low bit.
def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [a, b, c, d, e, f, g, h] := words.mapM String.toNat?
      | throw (IO.userError "expected eight natural costs")
    let cost : Cost := fun s =>
      match s app, s library, s budget with
      | false, false, false => a
      | false, false, true => b
      | false, true, false => c
      | false, true, true => d
      | true, false, false => e
      | true, false, true => f
      | true, true, false => g
      | true, true, true => h
    IO.println s!"{numerator cost app} {numerator cost library} {numerator cost budget}"
