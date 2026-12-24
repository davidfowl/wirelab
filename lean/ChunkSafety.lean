import Chunks

namespace Chunks

-- Necessary wire grammar for every successful size parse, even on input
-- that did not originate from our serializer.
theorem sizeTerminated (xs : Bytes) (acc : Option Nat) (n : Nat) (tail : Bytes)
    (h : readSize xs acc = some (n, tail)) :
    ∃ digits : Bytes, xs = digits ++ 13 :: 10 :: tail ∧
      (∀ b ∈ digits, unhex b ≠ none) ∧ (acc = none → digits ≠ []) := by
  induction xs generalizing acc with
  | nil => simp [readSize] at h
  | cons x xs ih =>
    by_cases hx : x = 13
    · subst x
      cases acc with
      | none => simp [readSize] at h
      | some a =>
        cases xs with
        | nil => simp [readSize] at h
        | cons y ys =>
          by_cases hy : y = 10
          · subst y
            simp [readSize] at h
            exact ⟨[], by simp [h.2]⟩
          · simp [readSize,hy] at h
    · cases hd : unhex x with
      | none => simp [readSize,hx,hd] at h
      | some d =>
        simp [readSize,hx,hd] at h
        obtain ⟨digits, rfl, valid, _⟩ := ih _ h
        exact ⟨x :: digits, by simp [hd]; exact valid⟩

-- Every successful decode consumes CRLF immediately after each declared
-- data region. The empty terminal chunk has an empty trailer section here.
inductive Valid : Bytes → Bytes → Bytes → Prop where
  | last (wire tail : Bytes) (size : readSize wire none = some (0,13 :: 10 :: tail)) :
      Valid wire [] tail
  | more (wire data next rest tail : Bytes)
      (size : readSize wire none = some (data.length,data ++ 13 :: 10 :: next))
      (positive : data.length ≠ 0) (later : Valid next rest tail) :
      Valid wire (data ++ rest) tail

theorem validDecode (fuel : Nat) (wire payload tail : Bytes)
    (h : decode fuel wire = some (payload,tail)) : Valid wire payload tail := by
  induction fuel generalizing wire payload with
  | zero => simp [decode] at h
  | succ f ih =>
    rw [decode] at h
    cases hs : readSize wire none with
    | none => simp [hs] at h
    | some pair =>
      obtain ⟨n,rest⟩ := pair
      simp [hs] at h
      cases hd : rest.drop n with
      | nil => simp [hd] at h
      | cons cr afterCr =>
        cases hl : afterCr with
        | nil => simp [hd,hl] at h
        | cons lf next =>
          rw [hl] at hd
          by_cases e : cr = 13
          · subst cr
            by_cases l : lf = 10
            · subst lf
              have bound : n ≤ rest.length := by
                have eq := congrArg List.length hd
                simp at eq
                omega
              cases n with
              | zero =>
                simp [hd] at h
                simp at hd
                subst rest
                obtain ⟨rfl,rfl⟩ := h
                exact .last _ _ hs
              | succ k =>
                cases hn : decode f next with
                | none => simp [hd,hn] at h
                | some result =>
                  obtain ⟨body,suffix⟩ := result
                  simp [hd,hn] at h
                  obtain ⟨rfl,rfl⟩ := h
                  have len : (rest.take (k+1)).length = k+1 := by simp [Nat.min_eq_left bound]
                  apply Valid.more wire (rest.take (k+1)) next body _ _ _ (ih _ _ hn)
                  · rw [len, ← hd, List.take_append_drop]
                    exact hs
                  · omega
            · simp [hd,l] at h
          · simp [hd,e] at h

theorem sizeAppend (wire suffix : Bytes) (acc : Option Nat) (n : Nat) (rest : Bytes)
    (ok : readSize wire acc = some (n,rest)) :
    readSize (wire ++ suffix) acc = some (n,rest ++ suffix) := by
  induction wire generalizing acc with
  | nil => simp [readSize] at ok
  | cons b bs ih =>
    by_cases cr : b = 13
    · subst b
      cases acc with
      | none => simp [readSize] at ok
      | some a =>
        cases bs with
        | nil => simp [readSize] at ok
        | cons lf tail =>
          by_cases h : lf = 10
          · subst lf
            simp [readSize] at ok
            simp [readSize,ok.1,ok.2]
          · simp [readSize,h] at ok
    · cases hex : unhex b with
      | none => simp [readSize,cr,hex] at ok
      | some d =>
        simp [readSize,cr,hex] at ok ⊢
        exact ih _ ok

end Chunks

#print axioms Chunks.sizeAppend
#print axioms Chunks.sizeTerminated
#print axioms Chunks.validDecode
