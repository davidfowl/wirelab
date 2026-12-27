import Std

namespace Cursor

abbrev Bytes := List UInt8

-- The two slices offered by deliver in src/blood/idle.blood. A two-vector
-- write starting in the head cannot also offer the trailing bytes.
def offer (head body tail : Bytes) (n : Nat) : Bytes :=
  if n < head.length then head.drop n ++ body
  else if n < head.length + body.length then body.drop (n - head.length) ++ tail
  else tail.drop (n - head.length - body.length)

theorem front (h b t : Bytes) (n : Nat) :
    ∃ rest, (h ++ b ++ t).drop n = offer h b t n ++ rest := by
  unfold offer
  split
  · rename_i before
    refine ⟨t, ?_⟩
    rw [List.drop_append_of_le_length (by simp; omega),
        List.drop_append_of_le_length (Nat.le_of_lt before)]
  · rename_i after
    have skip : (h ++ b ++ t).drop n = (b ++ t).drop (n - h.length) := by
      rw [List.append_assoc]
      have e : n = h.length + (n - h.length) := by omega
      exact (congrArg (fun i => (h ++ (b ++ t)).drop i) e).trans (List.drop_append _)
    rw [skip]
    split
    · exact ⟨[], by rw [List.drop_append_of_le_length (by omega), List.append_nil]⟩
    · refine ⟨[], ?_⟩
      rw [List.append_nil]
      have e : n - h.length = b.length + (n - h.length - b.length) := by omega
      exact (congrArg (fun i => (b ++ t).drop i) e).trans (List.drop_append _)

-- Any finite execution. A blocked send, poll or worker handback emits
-- nothing and preserves all three slices and the cursor. The transport
-- accepts exactly a prefix of the offered bytes on each successful call.
inductive Action where
  | pause
  | write (count : Nat)

inductive Run (h b t : Bytes) : Nat → List Action → Bytes → Nat → Prop where
  | stop (i) : Run h b t i [] [] i
  | pause {i xs wire j} : Run h b t i xs wire j → Run h b t i (.pause :: xs) wire j
  | write {i k xs wire j} : 0 < k → k ≤ (offer h b t i).length →
      Run h b t (i+k) xs wire j → Run h b t i (.write k :: xs) ((offer h b t i).take k ++ wire) j

theorem remaining {h b t : Bytes} {i xs wire j} (r : Run h b t i xs wire j) :
    wire ++ (h ++ b ++ t).drop j = (h ++ b ++ t).drop i := by
  induction r with
  | stop => simp
  | pause _ ih => exact ih
  | @write i k xs wire j _ within _ ih =>
    obtain ⟨rest, prefixEq⟩ := front h b t i
    have first : ((h ++ b ++ t).drop i).take k = (offer h b t i).take k := by
      rw [prefixEq, List.take_append_of_le_length within]
    rw [List.append_assoc, ih, ← List.drop_drop, ← first, List.take_append_drop]

theorem complete {h b t wire : Bytes} {xs} (r : Run h b t 0 xs wire (h ++ b ++ t).length) :
    wire = h ++ b ++ t := by
  simpa using remaining r

end Cursor

-- Compare the bytes of both slices together with native Blood on every
-- nonterminal cursor for three independent lengths from zero through four.
def main : IO Unit := do
  for i in [:5] do
    for j in [:5] do
      for k in [:5] do
        let h := "abcd".toUTF8.data.toList.take i
        let b := "efgh".toUTF8.data.toList.take j
        let t := "ijkl".toUTF8.data.toList.take k
        for n in [:i+j+k] do
          IO.println (String.mk ((Cursor.offer h b t n).map (fun c => Char.ofNat c.toNat)))
