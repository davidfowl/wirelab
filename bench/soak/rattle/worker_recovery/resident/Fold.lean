import Std

namespace BodyFold

-- #257. Reference the complete decoded byte sequence. Evaluate the
-- polynomial over naturals and reduce to 32 bits once at the end.
def digit (acc : Nat) (byte : UInt8) : Nat := acc * 31 + byte.toNat

def buffered (bytes : List UInt8) : Nat × UInt32 :=
  (bytes.length, UInt32.ofNat (bytes.foldl digit 0))

-- stream.patch adds a block length, then uses wrapping u32 operations
-- on every byte. The decoded size is assumed to fit the native usize.
def step (acc : UInt32) (byte : UInt8) : UInt32 :=
  acc * 31 + byte.toUInt32

def consume (state : Nat × UInt32) (block : List UInt8) : Nat × UInt32 :=
  (state.1 + block.length, block.foldl step state.2)

def stream (blocks : List (List UInt8)) : Nat × UInt32 :=
  blocks.foldl consume (0, 0)

theorem wrap (bytes : List UInt8) (acc : Nat) :
    bytes.foldl step (UInt32.ofNat acc) = UInt32.ofNat (bytes.foldl digit acc) := by
  induction bytes generalizing acc with
  | nil => rfl
  | cons byte rest ih =>
    have widen : UInt32.ofNat byte.toNat = byte.toUInt32 := by
      rw [← UInt8.toNat_toUInt32 byte, UInt32.ofNat_toNat]
    simp only [List.foldl_cons]
    rw [← ih, digit, UInt32.ofNat_add, UInt32.ofNat_mul, widen]
    rfl

theorem continuing (blocks : List (List UInt8)) (n acc : Nat) :
    blocks.foldl consume (n, UInt32.ofNat acc) =
      (n + blocks.flatten.length, UInt32.ofNat (blocks.flatten.foldl digit acc)) := by
  induction blocks generalizing n acc with
  | nil => simp
  | cons block rest ih =>
    simp only [List.foldl_cons, consume, wrap, List.flatten_cons,
      List.length_append, List.foldl_append, ih, Nat.add_assoc]

-- Assume successful decoding through the end of the message. This checks
-- aggregation for any segmentation. Transport and parsing are outside the model.
theorem segmented (blocks : List (List UInt8)) :
    stream blocks = buffered blocks.flatten := by
  have h := continuing blocks 0 0
  rw [Nat.zero_add] at h
  exact h

-- Resetting the accumulator at each read passes a single-block check
-- and preserves length even on the failing split.
def reset (blocks : List (List UInt8)) : Nat × UInt32 :=
  blocks.foldl (fun s b => consume (s.1, 0) b) (0, 0)

theorem resetLosesPrefix :
    reset [[1, 2]] = buffered [1, 2] ∧
    reset [[1], [2]] = (2, 2) ∧ stream [[1], [2]] = (2, 33) := by decide

#print axioms segmented
#print axioms resetLosesPrefix
end BodyFold
