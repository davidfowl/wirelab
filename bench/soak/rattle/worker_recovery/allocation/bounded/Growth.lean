import Std

namespace Growth

-- #257. Model a fresh vector and decoded content slices (RFC 9112 §7.1).
-- Assume each successful reservation gives exactly the requested capacity
-- and the arithmetic fits. The model excludes allocator overhead, transient
-- copies during growth, resident pages and the decoder itself.
structure State where
  body : List UInt8
  capacity : Nat

def geometric (capacity needed : Nat) : Nat :=
  max 8 (max (2 * capacity) needed)

def target (grant capacity needed : Nat) : Nat :=
  if capacity < needed then min grant (geometric capacity needed) else capacity

-- growth.patch tests spare slots, saturates doubling at usize::MAX and
-- passes the additional slots to reserve_exact. The grant fits in usize.
theorem nativeTarget (grant capacity len size wordMax : Nat)
    (used : len ≤ capacity) (fits : len + size ≤ grant) (word : grant ≤ wordMax) :
    let goal := min (max (max (min (2 * capacity) wordMax) 8) (len + size)) grant
    (if size > capacity - len then len + (goal - len) else capacity) =
      target grant capacity (len + size) := by
  simp only [target, geometric]
  split <;> split <;> omega

def append (grant : Nat) (s : State) (part : List UInt8) : State :=
  ⟨s.body ++ part, target grant s.capacity (s.body.length + part.length)⟩

def run (grant : Nat) (parts : List (List UInt8)) :=
  parts.foldl (append grant) ⟨[], 0⟩

-- The bound depends only on the grant and decoded length. The actual
-- requested capacity may vary with the same bytes in different slices.
-- On growth the old capacity was at most the new length minus one.
def Valid (grant : Nat) (s : State) : Prop :=
  s.body.length ≤ s.capacity ∧ s.capacity ≤ grant ∧
  s.capacity ≤ max 8 (2 * (s.body.length - 1)) ∧
  (0 < s.body.length → min grant 8 ≤ s.capacity) ∧
  (s.body.length = 0 → s.capacity = 0)

theorem step (grant : Nat) (s : State) (part : List UInt8)
    (prior : Valid grant s) (fits : s.body.length + part.length ≤ grant) :
    Valid grant (append grant s part) := by
  simp only [Valid, append, List.length_append, target, geometric] at *
  split <;> omega

theorem fold (grant : Nat) (parts : List (List UInt8)) (s : State)
    (prior : Valid grant s) (fits : s.body.length + parts.flatten.length ≤ grant) :
    let final := parts.foldl (append grant) s
    final.body = s.body ++ parts.flatten ∧ Valid grant final := by
  induction parts generalizing s with
  | nil => simpa using prior
  | cons part rest ih =>
    simp only [List.flatten_cons, List.length_append] at fits
    have next := step grant s part prior (by omega)
    have result := ih (append grant s part) next (by
      simp only [append, List.length_append]
      omega)
    simpa only [List.foldl_cons, List.flatten_cons, append, List.append_assoc] using result

-- This also covers every prefix of any fitting sequence, including
-- prefixes made up entirely of empty slices.
theorem bounded (grant : Nat) (parts : List (List UInt8))
    (fits : parts.flatten.length ≤ grant) :
    let s := run grant parts
    s.body = parts.flatten ∧ Valid grant s := by
  simpa [run] using fold grant parts ⟨[], 0⟩ (by simp [Valid]) (by simpa using fits)

-- Without the cap, the next byte after a slice just over half the grant
-- can grow the vector past the grant even though the payload fits.
theorem overshoot :
    let grant := 4194304
    let first := target grant 0 2097153
    let needed := first + 1
    needed ≤ grant ∧ geometric first needed > grant ∧ target grant first needed = grant := by
  decide

-- Reserving the full charge on first data passes the grant check alone.
theorem tiny :
    let grant := 4194304
    let eager : State := ⟨[1], grant⟩
    let small := run grant [[], [1]]
    eager.body = small.body ∧ eager.capacity ≤ grant ∧
    eager.capacity > max 8 (2 * (eager.body.length - 1)) ∧ small.capacity = 8 := by
  decide

#print axioms bounded
#print axioms nativeTarget
#print axioms overshoot
#print axioms tiny
end Growth

-- The native diagnostic sends each nonempty chunk with exactly one byte.
-- A decoder limited to the remaining chunk cannot coalesce adjacent slices.
def main : IO Unit := do
  for size in [:66] do
    let parts := (List.range size).map fun i => [(i + 1).toUInt8]
    let s := Growth.run 4194304 parts
    IO.println s!"prefix {size} {s.capacity}"
