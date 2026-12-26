import Std

namespace ChunkCapacity

-- One successful generated write per fresh HttpResponseBody, no previous
-- buffer. Assume the pool supplies the smallest fitting power of two. These
-- are the only buckets needed here, from the 8192 initial request through
-- 131072. The pool contract alone does not promise these exact sizes.
def bucket (need : Nat) : Nat :=
  if need ≤ 8192 then 8192 else if need ≤ 16384 then 16384
  else if need ≤ 32768 then 32768 else if need ≤ 65536 then 65536
  else 131072

def reserve (capacity used extra : Nat) : Nat :=
  if used + extra ≤ capacity then capacity
  else bucket (max (used + extra) (if capacity = 0 then 8192 else 2 * capacity))

-- Number reserves ten bytes, advances by four hex digits, then appends CRLF.
-- Fixed generated output starts with no rental and writes no framing.
def initial (chunked : Bool) : Nat :=
  if chunked then reserve (reserve 0 0 10) 4 2 else 0

def fill (chunked : Bool) (n : Nat) : Nat :=
  reserve (initial chunked) (if chunked then 6 else 0) n

-- At the blocked transport write the replaced array has already been returned.
def held (chunked : Bool) (n : Nat) : Nat :=
  if chunked then reserve (fill true n) (6 + n) 2 else fill false n

-- Count bytes in rentals of at least 64 KiB, including returned arrays.
-- The initial prefix rental is below this threshold.
def large (capacity : Nat) : Nat := if 65536 ≤ capacity then capacity else 0

def largeRentals (first last : Nat) : Nat :=
  large first + if last = first then 0 else large last

def rented (chunked : Bool) (n : Nat) : Nat :=
  largeRentals (fill chunked n) (held chunked n)

theorem boundary (n : Nat) (lo : 65528 ≤ n) (hi : n ≤ 65531) :
    16^3 ≤ n ∧ n < 16^4 ∧ initial true = 8192 ∧
    fill true n = (if n + 6 ≤ 65536 then 65536 else 131072) ∧
    (held true n ≠ fill true n ↔ n = 65529 ∨ n = 65530) ∧
    held true n = (if n + 8 ≤ 65536 then 65536 else 131072) ∧
    held false n = 65536 ∧ rented false n = 65536 := by
  have cases : n = 65528 ∨ n = 65529 ∨ n = 65530 ∨ n = 65531 := by omega
  rcases cases with rfl | rfl | rfl | rfl <;> decide

-- Eight independent writers simultaneously blocked, counting only their
-- generated body buffers. Neither column measures allocations or process RSS.
def eight (chunked : Bool) (n : Nat) : Nat × Nat :=
  (8 * held chunked n, 8 * rented chunked n)

theorem totals :
    eight true 65528 = (524288, 524288) ∧
    eight true 65529 = (1048576, 1572864) ∧
    eight true 65530 = (1048576, 1572864) ∧
    eight true 65531 = (1048576, 1048576) := by decide

theorem fixed (n : Nat) (lo : 65528 ≤ n) (hi : n ≤ 65531) :
    eight false n = (524288, 524288) := by
  obtain ⟨_, _, _, _, _, _, h, r⟩ := boundary n lo hi
  simp [eight, h, r]

-- The private variant reserves two more bytes, but the writer sees only
-- the first n. Count still advances by n before the ordinary CRLF append.
def alignedEight (n : Nat) : Nat × Nat :=
  let first := reserve (initial true) 6 (n + 2)
  let last := reserve first (6 + n) 2
  (8 * last, 8 * largeRentals first last)

theorem alignment (n : Nat) (lo : 65528 ≤ n) (hi : n ≤ 65531) :
    (alignedEight n).1 = (eight true n).1 ∧
    (alignedEight n).2 = (alignedEight n).1 ∧
    ((alignedEight n).2 < (eight true n).2 ↔ n = 65529 ∨ n = 65530) ∧
    (eight true n).2 - (alignedEight n).2 =
      (if n = 65529 ∨ n = 65530 then 524288 else 0) := by
  have cases : n = 65528 ∨ n = 65529 ∨ n = 65530 ∨ n = 65531 := by omega
  rcases cases with rfl | rfl | rfl | rfl <;> decide

-- Compare a row for eight simultaneous writes. Borrowed chunks keep the
-- payload in caller memory and use only a small framing rental. Final
-- returns are cumulative, including any returns made before the hold.
def agrees (aligned : Bool) (shape n caller heldBytes rentedBytes early final : Nat) : Bool :=
  let expected := match shape with
    | 0 => if aligned then alignedEight n else eight true n
    | 1 => eight false n
    | _ => (0, 0)
  65528 ≤ n && n ≤ 65531 && shape ≤ 2 &&
    caller == (if shape == 2 then 8 * n else 0) &&
    heldBytes == expected.1 && rentedBytes == expected.2 &&
    early == rentedBytes - heldBytes && final == rentedBytes

example : agrees false 0 65529 0 1048576 1572864 524288 1572864 := by decide
example : agrees true 0 65529 0 1048576 1048576 0 1048576 := by decide
example : agrees true 1 65529 0 524288 524288 0 524288 := by decide
example : agrees false 2 65529 524232 0 0 0 0 := by decide
example : ¬ agrees true 3 65529 0 0 0 0 0 := by decide
example : ¬ agrees true 2 65532 524256 0 0 0 0 := by decide
example : ¬ agrees false 0 65529 0 1048576 1572864 0 1572864 := by decide

#print axioms alignment
#print axioms boundary
#print axioms totals
#print axioms fixed
end ChunkCapacity
