import Std

namespace Fresh

-- One run, one key. After each PUT, the client checks the entire GET body
-- on the original connection before issuing another PUT. Model only that
-- byte comparison. The ordering, socket identity and server are assumptions.
-- Warmup uses tag 0. Measured writes use 1 through 80 without wrapping.
def upload (number : Nat) (tail : List UInt8) : List UInt8 :=
  UInt8.ofNat number :: tail

-- Even different suffixes or lengths cannot disguise an earlier tag.
theorem rejectEarlier (old current : Nat) (older expected : List UInt8)
    (earlier : old < current) (bound : current ≤ 80) :
    upload old older ≠ upload current expected := by
  intro same
  unfold upload at same
  have tags := congrArg UInt8.toNat (List.cons.inj same).1
  simp only [UInt8.toNat_ofNat'] at tags
  omega

theorem rejectWarmup (current : Nat) (warm expected : List UInt8)
    (measured : 1 ≤ current) (bound : current ≤ 80) :
    upload 0 warm ≠ upload current expected :=
  rejectEarlier 0 current warm expected measured bound

-- A length-only check would accept the previous value at operation 2.
theorem lengthOnly (tail : List UInt8) :
    (upload 1 tail).length = (upload 2 tail).length ∧ upload 1 tail ≠ upload 2 tail :=
  ⟨rfl, rejectEarlier 1 2 tail tail (by decide) (by decide)⟩

end Fresh
