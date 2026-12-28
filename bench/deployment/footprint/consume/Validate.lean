import Std

namespace Consume

-- Program.cs after matching the upload id. Assume successful decoding to
-- verified end, in order, and IndexOfAnyExcept checking exactly the slice.
def buffered (id : UInt8) (size : Nat) (bytes : List UInt8) : Bool :=
  bytes.length == size && bytes.all (· == id)

def streaming (id : UInt8) (size total : Nat) : List (List UInt8) → Bool
  | [] => total == size
  | part :: rest =>
    if part.length > size - total then false
    else part.all (· == id) && streaming id size (total + part.length) rest

-- Start at zero. Each recursive call preserves total ≤ size, so subtraction
-- is exact and the addition fits whenever size fits the server's Int32.
theorem step (size total n : Nat) (prior : total ≤ size) (fits : ¬ n > size - total) :
    total + n ≤ size ∧ total + n + (size - total - n) = size := by omega

theorem remaining (id : UInt8) (size total : Nat) (parts : List (List UInt8))
    (bound : total ≤ size) :
    streaming id size total parts = buffered id (size - total) parts.flatten := by
  induction parts generalizing total with
  | nil =>
    apply Bool.eq_iff_iff.mpr
    simp [streaming, buffered]
    omega
  | cons part rest ih =>
    rw [streaming, List.flatten_cons]
    split
    · have over : part.length + rest.flatten.length ≠ size - total := by omega
      simp [buffered, -List.length_flatten, over]
    · rename_i fits
      rw [ih _ (step _ _ _ bound fits).1]
      have lengths : rest.flatten.length = size - (total + part.length) ↔
          part.length + rest.flatten.length = size - total := by omega
      apply Bool.eq_iff_iff.mpr
      simp only [buffered, List.length_append, List.all_append, Bool.and_eq_true, beq_iff_eq, lengths]
      exact and_left_comm

theorem segmentation (id : UInt8) (size : Nat) (parts : List (List UInt8)) :
    streaming id size 0 parts = buffered id size parts.flatten := by
  simpa using remaining id size 0 parts (Nat.zero_le _)

theorem exactBytes (id : UInt8) (size : Nat) (parts : List (List UInt8)) :
    streaming id size 0 parts = true ↔
    parts.flatten.length = size ∧ ∀ b ∈ parts.flatten, b = id := by
  simp only [segmentation, buffered, Bool.and_eq_true, List.all_eq_true, beq_iff_eq]

end Consume
