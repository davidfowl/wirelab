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
-- available bytes can consume anything. A miss still yields the checked content prefix.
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

-- In scanning state, one bulk copy is equivalent to a table step for
-- each byte when all of them are content and fit the remaining budget.
theorem bulk (cap : Nat) (rev run : Bytes)
    (bound : rev.length + run.length ≤ cap) (valid : ∀ b ∈ run, allowed b) :
    feed compiled cap (.scan rev) run = .scan (run.reverse ++ rev) := by
  induction run generalizing rev with
  | nil => simp [feed]
  | cons b bs ih =>
    have ok : compiled b false = 1 := by
      simpa [compiled, lookup] using (textIff b).mpr (valid b (by simp))
    simp only [List.length_cons] at bound
    have fits : rev.length < cap := by omega
    change feed compiled cap (advance compiled cap (.scan rev) b) bs = _
    simp only [advance, ok, fits, List.reverse_cons, List.append_assoc,
      List.singleton_append, ↓reduceIte, Nat.reduceEqDiff, and_self]
    exact ih (b :: rev) (by simp; omega) (fun x hx => valid x (by simp [hx]))

-- Take the shorter of the checked run and the remaining budget. The
-- first stop or first excess byte is still part of the unread suffix.
def copiedPrefix (cap : Nat) (rev xs : Bytes) :=
  (xs.takeWhile text).take (cap - rev.length)

def resume (cap : Nat) (rev xs : Bytes) :=
  let copied := copiedPrefix cap rev xs
  feed compiled cap (.scan (copied.reverse ++ rev)) (xs.drop copied.length)

theorem resumeSame (cap : Nat) (rev xs : Bytes) (bound : rev.length ≤ cap) :
    resume cap rev xs = feed compiled cap (.scan rev) xs := by
  have fits : rev.length + (copiedPrefix cap rev xs).length ≤ cap := by
    simp only [copiedPrefix, List.length_take]; omega
  have valid : ∀ b ∈ copiedPrefix cap rev xs, allowed b :=
    fun b hb => prefixAllowed xs b (List.mem_of_mem_take hb)
  have parts : copiedPrefix cap rev xs ++ xs.drop (copiedPrefix cap rev xs).length = xs := by
    have h : (xs.takeWhile text).take (cap - rev.length) <+: xs :=
      (List.take_prefix _ _).trans (List.takeWhile_prefix _)
    exact (congrArg (· ++ xs.drop (copiedPrefix cap rev xs).length)
      (List.prefix_iff_eq_take.mp h)).trans (List.take_append_drop _ _)
  unfold resume
  dsimp only
  rw [← bulk cap rev _ fits valid, ← StrictLine.split, parts]

def read (cap : Nat) (buffer later : Bytes) : State :=
  match probe cap buffer with
  | some (line, rest) => .done line (rest ++ later)
  | none => feed compiled cap (resume cap [] buffer) later

theorem same (cap : Nat) (buffer later : Bytes) :
    read cap buffer later = feed compiled cap (.scan []) (buffer ++ later) := by
  rw [StrictLine.split]
  unfold read
  cases h : probe cap buffer with
  | none => rw [resumeSame cap [] buffer (by simp)]
  | some pair =>
    obtain ⟨line, rest⟩ := pair
    rw [(completeIff ..).mpr ((hit ..).mp h), done]

theorem exact (cap : Nat) (buffer later line tail : Bytes) :
    read cap buffer later = .done line tail ↔ grammar cap (buffer ++ later) line tail := by
  rw [same, completeIff]

#print axioms observed
#print axioms hit
#print axioms bulk
#print axioms resumeSame
#print axioms same
#print axioms exact
end BufferedLine
