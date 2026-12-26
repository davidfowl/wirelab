import Std

namespace HttpDate

-- RFC 9110 §§5.6.7 and 6.6.1. Assume a successful formatter whose
-- 29 bytes depend only on the UTC second, and one coherent snapshot
-- of a key and its bytes. This model checks the reuse decision.
-- Formatting, atomic publication and the compiled writer are separate.
abbrev Bytes := Vector UInt8 29
abbrev Entry := Nat × Bytes

def second (ticks : Nat) : Nat := ticks / 10000000

def valid (format : Nat → Bytes) : Option Entry → Prop
  | none => True
  | some (key, bytes) => bytes = format key

def select (hit : Nat → Nat → Bool) (format : Nat → Bytes)
    (ticks : Nat) (cache : Option Entry) : Entry :=
  let now := second ticks
  match cache with
  | some (key, bytes) => if hit now key then (key, bytes) else (now, format now)
  | none => (now, format now)

-- Equality of the entire entry covers both bytes for this response
-- and the key and bytes available for reuse on the next call.
theorem exact (format : Nat → Bytes) (ticks : Nat) (cache : Option Entry)
    (ok : valid format cache) :
    select (· == ·) format ticks cache = (second ticks, format (second ticks)) := by
  rcases cache with _ | ⟨key, bytes⟩
  · rfl
  · change bytes = format key at ok
    by_cases same : second ticks = key <;> simp [select, ok, same]

-- The clock may move in either direction between arbitrary samples.
theorem preserves (format : Nat → Bytes) (ticks : Nat) (cache : Option Entry)
    (ok : valid format cache) :
    valid format (some (select (· == ·) format ticks cache)) := by
  rw [exact format ticks cache ok]
  rfl

-- The .NET candidate reserves key 0 for the default-initialized
-- thread slot. All DateTime ticks through MaxValue fit after encoding.
def storedKey (ticks : Nat) : Nat := second ticks + 1

theorem inRange (ticks : Nat) (bound : ticks ≤ 3155378975999999999) :
    0 < storedKey ticks ∧ storedKey ticks ≤ 9223372036854775807 := by
  unfold storedKey second
  omega

theorem sameKey (a b : Nat) :
    storedKey a = storedKey b ↔ second a = second b := by
  simp [storedKey]

-- Without the offset, an uninitialized slot would appear to hold
-- a valid sample for the entire first second.
example : second 9999999 = 0 ∧ storedKey 9999999 ≠ 0 := by decide

-- One tick back across a second boundary. Reusing a future value
-- whenever the sampled second is at most the key returns stale bytes.
theorem rollback (format : Nat → Bytes) (different : format 1 ≠ format 0) :
    valid format (some (1, format 1)) ∧
    (select (fun now key => decide (now ≤ key)) format 9999999
      (some (1, format 1))).2 ≠ format (second 9999999) := by
  exact ⟨rfl, different⟩

-- The first two UTC seconds in the DateTime calendar give concrete
-- distinguishable bytes. No other second is queried by this example.
example :
    let first : Bytes := ⟨"Mon, 01 Jan 0001 00:00:00 GMT".toUTF8.data, by decide⟩
    let next : Bytes := ⟨"Mon, 01 Jan 0001 00:00:01 GMT".toUTF8.data, by decide⟩
    let format := fun n : Nat => if n = 0 then first else next
    (select (fun now key => decide (now ≤ key)) format 9999999
      (some (1, next))).2 ≠ first := by
  exact (rollback _ (by decide)).2

end HttpDate
