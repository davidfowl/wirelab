import StrictLineIL
import SearchBytes

namespace BufferedLine
open StrictLine StrictLineIL

-- This is membership observed on the initialized .NET SearchValues instance.
-- The table for CR and LF comes from the same assembly as the search set.
set_option maxRecDepth 8192
set_option maxHeartbeats 1500000

def text (b : Octet) := !(SearchBytes.stops[b.val]?.getD true)

theorem observed : SearchBytes.stops =
    (List.range 256).map (fun n => classify n false != 1) := by rfl

theorem textIffAllowed (b : Octet) : text b = true ↔ allowed b := by
  rw [← textIff]
  simp [text, observed, List.getElem?_range, b.isLt, decision]

theorem prefixAllowed (xs : Bytes) : ∀ b ∈ xs.takeWhile text, allowed b := by
  induction xs with
  | nil => simp
  | cons b xs ih =>
    by_cases ok : text b = true
    · simp [ok, (textIffAllowed b).mp ok]
      exact ih
    · simp [ok]

-- IndexOfAny returns the first stop. Only a complete CRLF within the
-- available bytes can consume anything. The scalar reader handles misses.
def probe (cap : Nat) (xs : Bytes) : Option (Bytes × Bytes) :=
  let line := xs.takeWhile text
  match xs.dropWhile text with
  | a :: b :: rest =>
      if SearchBytes.fits line.length cap ∧ compiled a false = 2 ∧ compiled b true = 3
      then some (line, rest) else none
  | _ => none

theorem hit (cap : Nat) (xs line tail : Bytes) :
    probe cap xs = some (line, tail) ↔ grammar cap xs line tail := by
  constructor
  · intro h
    unfold probe at h
    generalize cut : xs.dropWhile text = rem at h
    have parts : xs.takeWhile text ++ rem = xs := by rw [← cut]; simp
    match rem with
    | [] | [_] => simp at h
    | a :: b :: rest =>
      simp only [SearchBytes.fits, compiled, lookup, Option.getD_some, crIff, lfIff] at h
      split at h
      next ok =>
        obtain ⟨bound, rfl, rfl⟩ := ok
        simp at h
        obtain ⟨rfl, rfl⟩ := h
        exact ⟨by simpa [List.append_assoc] using parts.symm, bound, prefixAllowed xs⟩
      next => contradiction
  · rintro ⟨rfl, bound, valid⟩
    have good : ∀ b ∈ line, text b := fun b hb => (textIffAllowed b).mpr (valid b hb)
    have stop : text 13 = false := by
      rw [← Bool.not_eq_true, textIffAllowed]
      decide
    simp [probe, List.append_assoc, List.takeWhile_append_of_pos good,
          List.dropWhile_append_of_pos good, stop, bound, SearchBytes.fits, compiled, lookup, crIff, lfIff]

-- On a miss the *whole* buffer is passed to the scalar reader. A hit
-- returns the original suffix followed by all later bytes in order.
def read (cap : Nat) (buffer later : Bytes) : State :=
  match probe cap buffer with
  | some (line, rest) => .done line (rest ++ later)
  | none => feed compiled cap (feed compiled cap (.scan []) buffer) later

theorem same (cap : Nat) (buffer later : Bytes) :
    read cap buffer later = feed compiled cap (.scan []) (buffer ++ later) := by
  rw [StrictLine.split]
  unfold read
  cases h : probe cap buffer with
  | none => rfl
  | some pair =>
    obtain ⟨line, rest⟩ := pair
    rw [(completeIff ..).mpr ((hit ..).mp h), done]

theorem exact (cap : Nat) (buffer later line tail : Bytes) :
    read cap buffer later = .done line tail ↔ grammar cap (buffer ++ later) line tail := by
  rw [same, completeIff]

#print axioms observed
#print axioms hit
#print axioms same
#print axioms exact
end BufferedLine
