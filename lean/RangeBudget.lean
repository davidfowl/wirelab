import ByteRanges

namespace RangeBudget
open ByteRanges

-- An item is an empty list element or a nonempty, independently validated
-- range member. Invalid sets are handled by the reader before publication.
abbrev Item := Option Request

def scan : Nat → Nat → List Item → Bool
  | _, _, [] => true
  | 0, _, some _ :: _ => false
  | _, 0, none :: _ => false
  | m+1, e, some _ :: xs => scan m e xs
  | m, e+1, none :: xs => scan m e xs

def members : List Item → Nat
  | [] => 0
  | none :: xs => members xs
  | some _ :: xs => 1 + members xs

theorem limits (m e : Nat) (xs : List Item) :
    scan m e xs = true ↔ members xs ≤ m ∧ xs.length ≤ members xs + e := by
  induction xs generalizing m e with
  | nil => simp [scan,members]
  | cons hd xs ih =>
    have bound : members xs ≤ xs.length := by
      clear ih
      induction xs with
      | nil => simp [members]
      | cons x xs h => cases x <;> simp [members] <;> omega
    cases hd <;> cases m <;> cases e <;> simp [scan,members,ih] <;> omega

-- A successful merge retains at most one half-open interval. Gaps may
-- grow the returned span, but no position is sent twice in the model.
def hull (n : Nat) (rs : List Request) : Nat × Nat :=
  match rs with
  | [] => (n,0)
  | r::rest =>
    let s := bounds n r
    let t := hull n rest
    if s.1 < s.2 then (min s.1 t.1, max s.2 t.2) else t

theorem contained (n : Nat) (rs : List Request) :
    (hull n rs).1 ≤ n ∧ (hull n rs).2 ≤ n ∧
    ∀ i, (∃ r ∈ rs, wants n i r) → (hull n rs).1 ≤ i ∧ i < (hull n rs).2 := by
  induction rs with
  | nil => simp [hull]
  | cons r rs ih =>
    have stop : (bounds n r).2 ≤ n := by cases r <;> simp [bounds] <;> omega
    have keep (i : Nat) (h : ∃ x ∈ r::rs, wants n i x) :
        ((bounds n r).1 ≤ i ∧ i < (bounds n r).2) ∨
        ((hull n rs).1 ≤ i ∧ i < (hull n rs).2) := by
      obtain ⟨x,hx,hi⟩ := h
      rcases List.mem_cons.mp hx with e | e
      · subst x
        exact Or.inl ((membership n i r).mpr hi)
      · exact Or.inr (ih.2.2 i ⟨x,e,hi⟩)
    simp only [hull]
    split <;> refine ⟨?_,?_,?_⟩ <;> first | omega | intro i h; have := keep i h; omega

def outputSize (n : Nat) (rs : List Request) :=
  if scan 16 16 (rs.map some) then (hull n rs).2 - (hull n rs).1 else n

theorem oneRepresentation (n : Nat) (rs : List Request) : outputSize n rs ≤ n := by
  have h := contained n rs
  unfold outputSize
  split <;> omega

-- Decimal folding clips to the representation length after each digit.
-- Even the intermediate fits Int32 at the current resource budget.
theorem intermediate (acc n : Nat) (d : Fin 10) (cap : n ≤ 16777216) :
    10 * min n acc + d.val < 2147483648 ∧
    min n (10 * min n acc + d.val) = min n (10 * acc + d.val) := by omega

theorem overLimit (n : Nat) (rs : List Request) (many : 16 < rs.length) :
    outputSize n rs = n := by
  have h : members (rs.map some) = rs.length := by
    clear many
    induction rs with
    | nil => rfl
    | cons x xs ih => simp [members,ih,Nat.add_comm]
  unfold outputSize
  simp [limits,h,Nat.not_le.mpr many]

#print axioms overLimit
#print axioms limits
#print axioms contained
#print axioms oneRepresentation
#print axioms intermediate
end RangeBudget
