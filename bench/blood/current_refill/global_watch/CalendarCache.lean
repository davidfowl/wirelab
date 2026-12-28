import Std

-- Int division here is Euclidean. On the negative branch express
-- Blood's truncation of ns+1 using a nonnegative dividend.
def wallSecond (ns : Int) : Int :=
  if ns < 0 then -((-(ns + 1)) / 1000000000) - 1 else ns / 1000000000

theorem floorSecond (ns : Int) : wallSecond ns = ns / 1000000000 := by
  unfold wallSecond
  split <;> omega

theorem wordBounds (ns : Int) (lo : -(2^63) ≤ ns) (hi : ns < 2^63) :
    -(2^63) ≤ wallSecond ns ∧ wallSecond ns < 2^63 ∧
    (ns < 0 → -(2^63) ≤ ns + 1 ∧ ns + 1 < 2^63) := by
  rw [floorSecond]
  omega

abbrev Line := List UInt8
abbrev Cache := Option (Int × Line)

-- An empty buffer is the cold state. Assume format returns exactly
-- the required line for each UTC second.
def valid (format : Int → Line) (cache : Cache) : Prop :=
  ∀ s line, cache = some (s, line) → line = format s

def step (format : Int → Line) (cache : Cache) (ns : Int) : Line × Cache :=
  let second := wallSecond ns
  match cache with
  | some (s, bytes) =>
    if s = second then (bytes, cache)
    else (format second, some (second, format second))
  | none => (format second, some (second, format second))

theorem cold (format : Int → Line) : valid format none := by
  simp [valid]

-- No hypothesis about the previous sample or the direction of the clock.
theorem exactLine (format : Int → Line) (cache : Cache) (ns : Int)
    (h : valid format cache) :
    (step format cache ns).1 = format (ns / 1000000000) ∧
    valid format (step format cache ns).2 := by
  rw [← floorSecond]
  cases cache with
  | none => simp [step, valid]
  | some entry =>
    obtain ⟨s, bytes⟩ := entry
    have eq := h s bytes rfl
    by_cases hit : s = wallSecond ns
    · subst s
      simp [step, valid, eq]
    · simp [step, valid, hit]

example : wallSecond (-1) ≠ wallSecond 0 := by decide

def main : IO Unit := do
  for n in [-(2^63), -2000000001, -2000000000, -1999999999,
            -1000000001, -1000000000, -999999999, -1, 0, 1,
            999999999, 1000000000, 1000000001, 2^63 - 1] do
    IO.println s!"{n} {wallSecond n}"
