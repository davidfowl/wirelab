import Std

-- A successful first receive fills [0,n). Consuming a complete prefix
-- leaves the entire successor prefix, even if the backing bucket is larger.
theorem firstWindow (bucket : List UInt8) (n k : Nat)
    (fits : n ≤ bucket.length) (used : k ≤ n) :
    let bytes := bucket.take n
    bytes.take k ++ bytes.drop k = bytes ∧
    (bytes.drop k).length = n - k ∧
    ((bytes.drop k).isEmpty = true ↔ k = n) := by
  simp only [List.take_append_drop, List.length_drop, List.length_take, Nat.min_eq_left fits,
             List.isEmpty_iff_length_eq_zero]
  exact ⟨trivial, trivial, by omega⟩
