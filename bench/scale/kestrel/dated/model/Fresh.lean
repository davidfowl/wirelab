import Std

namespace DateStamp

structure Stamp where
  second : Nat
  bytes : List UInt8

-- A successful UTC formatter depends only on the whole second.
abbrev FormatUTC := Nat → List UInt8

def valid (format : FormatUTC) (slot : Option Stamp) : Prop :=
  ∀ s, slot = some s → s.bytes = format s.second

-- CopyDate keeps a local reference. A miss also publishes that same value.
def choose (format : FormatUTC) (ticks : Nat) (seen : Option Stamp) : Stamp × Bool :=
  let second := ticks / 10000000
  match seen with
  | some s => if s.second = second then (s, false) else (⟨second, format second⟩, true)
  | none => (⟨second, format second⟩, true)

theorem fresh (format : FormatUTC) (ticks : Nat) (seen : Option Stamp)
    (ok : valid format seen) :
    (choose format ticks seen).1 =
      ⟨ticks / 10000000, format (ticks / 10000000)⟩ := by
  cases seen with
  | none => rfl
  | some s =>
    have h := ok s rfl
    by_cases same : s.second = ticks / 10000000
    · cases s
      simp_all [choose]
    · simp [choose, same]

-- Another writer may have published between the read and this write.
-- A hit leaves its value alone. A miss can replace it even after rollback.
theorem publication (format : FormatUTC) (ticks : Nat) (seen current : Option Stamp)
    (ok : valid format seen) (other : valid format current) :
    valid format (if (choose format ticks seen).2 then
      some (choose format ticks seen).1 else current) := by
  split
  · rw [fresh format ticks seen ok]
    simp [valid]
  · exact other

end DateStamp
