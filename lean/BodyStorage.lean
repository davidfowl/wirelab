import Std

namespace BodyStorage

-- The parser delivers whole blocks followed by a possibly partial tail.
-- The unused suffix may contain arbitrary bytes from a previous rental.
abbrev Bytes := List UInt8

def copy (blocks : List Bytes) (tail : Bytes) (used : Nat) : Bytes :=
  blocks.foldl (· ++ ·) [] ++ tail.take used

private theorem copied (blocks : List Bytes) (acc : Bytes) :
    blocks.foldl (· ++ ·) acc = acc ++ blocks.flatten := by
  induction blocks generalizing acc with
  | nil => simp
  | cons b bs ih => simp [ih]

theorem exact (blocks : List Bytes) (last unused : Bytes) :
    copy blocks (last ++ unused) last.length = blocks.flatten ++ last := by
  simp [copy, copied]

theorem segmented (a b : List Bytes) (x y s t : Bytes)
    (same : a.flatten ++ x = b.flatten ++ y) :
    copy a (x ++ s) x.length = copy b (y ++ t) y.length := by
  rw [exact, exact, same]

-- Local policy at a growth point. A known length must have room for the
-- next byte. Beyond the initial allowance, missing bytes cannot outnumber
-- those already staged. Unknown length uses 0 and never qualifies.
def MayOwn (initial received declared : Nat) : Prop :=
  received < declared ∧ (declared ≤ initial ∨ declared - received ≤ received)

theorem progress {initial received declared : Nat}
    (allowed : MayOwn initial received declared) (large : initial < declared) :
    declared ≤ 2 * received := by
  unfold MayOwn at allowed
  omega

theorem unknown (initial received : Nat) : ¬MayOwn initial received 0 := by
  simp [MayOwn]

-- A valid size alone would authorize allocating 16 MiB on the first byte.
example : 16777216 ≤ (16777216 : Nat) ∧ ¬MayOwn 8192 1 16777216 := by
  unfold MayOwn
  omega

#print axioms exact
#print axioms segmented
#print axioms progress
#print axioms unknown
end BodyStorage
