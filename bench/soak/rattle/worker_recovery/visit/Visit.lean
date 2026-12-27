import Std

namespace Visit

-- Only the buffered path feeds heads, chunk delimiters and trailer fields.
-- For fixed or one-chunk payloads the driver gives the payload offset and
-- length. It uses length zero when the direct path is ineligible.
structure Span where
  capacity : Nat
  first : Nat
  size : Nat
  cursor : Nat
  offer : Nat
  received : Nat

-- An 8 KiB direct offer on the original reader cannot be identified
-- by size alone and may take the buffered alternative in this check.
def fits (r : Span) : Prop :=
  0 < r.received ∧ r.received ≤ r.offer ∧
  (r.offer = r.capacity ∨
    (r.first + 8192 ≤ r.cursor ∧ 8192 ≤ r.offer ∧
     r.offer ≤ 65536 ∧ r.cursor + r.offer ≤ r.first + r.size))

instance (r : Span) : Decidable (fits r) := by unfold fits; infer_instance

theorem directWithinPayload (r : Span) (valid : fits r) (distinct : r.offer ≠ r.capacity) :
    r.first + 8192 ≤ r.cursor ∧ r.cursor < r.cursor + r.received ∧
    r.cursor + r.received ≤ r.first + r.size := by
  unfold fits at valid
  omega

-- collect_into selects step_direct only with at least 8 KiB left.
-- read_more skips an empty buffer if the destination fits the capacity.
theorem bypass (capacity left window : Nat)
    (small : capacity ≤ 8192) (ready : 8192 ≤ left)
    (lo : 8192 ≤ window) (hi : window ≤ 65536) :
    capacity ≤ min window left ∧ min window left ≤ left ∧ min window left ≤ 65536 := by
  omega

-- Refill copies the consumed prefix. Even if the bytes after the body
-- include the next request, splitting the prefix across refills cannot
-- change the suffix, assuming faithful take/drop on the stream.
theorem suffix (stream : List UInt8) (first second : Nat) :
    (stream.drop first).drop second = stream.drop (first + second) ∧
    stream.take first ++ (stream.drop first).take second = stream.take (first + second) := by
  simp [List.take_add]

-- Changes to the offered size leave the returned count unchanged.
-- Direct too early, crossing the end by one, and an ineligible chunk.
example : ¬ fits ⟨4096, 50, 32768, 8241, 8192, 100⟩ := by decide
example : ¬ fits ⟨4096, 50, 16383, 8242, 8192, 100⟩ := by decide
example : ¬ fits ⟨4096, 50, 0, 8242, 8192, 100⟩ := by decide
-- This offer could just be an ordinary 8 KiB refill.
example : fits ⟨8192, 50, 0, 8242, 8192, 100⟩ := by decide

end Visit

def main : IO Unit := do
  let input ← IO.getStdin
  let mut total := 0
  let mut direct := 0
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let [some c, some h, some s, some p, some o, some n] :=
      (line.trim.splitOn " ").map String.toNat?
      | throw (IO.userError "invalid span")
    unless decide (Visit.fits ⟨c,h,s,p,o,n⟩) do throw (IO.userError s!"bad offer {line}")
    total := total + n
    if o != c then direct := direct + 1
  IO.println s!"{total} {direct}"
