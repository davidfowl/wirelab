import RangeBudget

namespace RangeMerge
open ByteRanges RangeBudget
abbrev Span := Nat × Nat

-- Two actual requested positions can be joined with fewer than 64
-- intervening octets. No endpoint subtraction in this specification.
def near (s t : Span) : Prop :=
  ∃ i j : Nat, s.1 ≤ i ∧ i < s.2 ∧ t.1 ≤ j ∧ j < t.2 ∧
    i ≤ j + 64 ∧ j ≤ i + 64

def fits (s t : Span) : Bool :=
  decide (s.1 ≤ t.2 + 63 ∧ t.1 ≤ s.2 + 63)

theorem exactGap (s t : Span) (a : s.1 < s.2) (b : t.1 < t.2) :
    fits s t = true ↔ near s t := by
  simp only [fits,decide_eq_true_eq,near]
  constructor
  · intro h
    exact ⟨min (s.2-1) (max s.1 t.1),min (t.2-1) (max s.1 t.1),by omega⟩
  · rintro ⟨i,j,h⟩
    omega

-- The list holds the latest member first. The recursive result is
-- the already processed wire prefix. A refusal is terminal.
def merge (n : Nat) : List Request → Option Span
  | [] => some (n,0)
  | r :: rs => do
    let t ← merge n rs
    let s := bounds n r
    if s.1 ≥ s.2 then return t
    if t.1 < t.2 && !fits s t then none
    else return (min s.1 t.1,max s.2 t.2)

def cost (s : Span) := s.2 - s.1

theorem shape (n : Nat) (rs : List Request) :
    (hull n rs).1 < (hull n rs).2 ∨ hull n rs = (n,0) := by
  induction rs with
  | nil => exact Or.inr rfl
  | cons r rs ih =>
    simp only [hull]
    split
    · left; omega
    · exact ih

theorem successful (n : Nat) (rs : List Request) (p : Span) (ok : merge n rs = some p) :
    p = hull n rs ∧ cost p ≤ n ∧
    cost p ≤ (rs.map (fun r => cost (bounds n r))).sum + 63 * (rs.length - 1) := by
  induction rs generalizing p with
  | nil => simp [merge] at ok; subst p; simp [hull,cost]
  | cons r rs ih =>
    cases ht : merge n rs with
    | none => simp [merge,ht] at ok
    | some t =>
      obtain ⟨eq,_,budget⟩ := ih t ht
      subst t
      have stop : (bounds n r).2 ≤ n := by cases r <;> simp [bounds] <;> omega
      have bound := contained n rs
      have len : (hull n rs).1 < (hull n rs).2 → rs.length > 0 := by
        cases rs <;> simp [hull]
      simp [merge,ht, fits] at ok
      simp only [hull,List.map_cons,List.sum_cons,List.length_cons,cost] at *
      split at ok
      · cases ok
        rw [if_neg (by omega)]
        exact ⟨rfl,by omega,by omega⟩
      · split at ok
        · contradiction
        · cases ok
          rw [if_pos (by omega)]
          refine ⟨rfl,by omega,?_⟩
          rcases shape n rs with nonempty | empty
          · have := len nonempty
            omega
          · rw [empty]
            have first : (bounds n r).1 ≤ n := by cases r <;> simp [bounds] <;> omega
            omega

theorem terminal (n : Nat) (rs more : List Request) (bad : merge n rs = none) :
    merge n (more ++ rs) = none := by
  induction more with
  | nil => exact bad
  | cons a as ih => simp [merge,ih]

example : merge 130 [.closed 64 64,.closed 128 128,.closed 0 0] = none := by decide
example : merge 130 [.closed 128 128,.closed 64 64,.closed 0 0] = some (0,129) := by decide
-- For positive k, even k larger than n, saturating subtraction gives
-- the first byte. The explicit last position may overshoot the resource.
theorem tailForms (n k last : Nat) (h : 0 < k) (large : n ≤ last+1) :
    (n ≠ 0 → valid (.closed (n-k) last)) ∧
    bounds n (.suffix k) = bounds n (.openEnd (n-k)) ∧
    bounds n (.suffix k) = bounds n (.closed (n-k) last) := by
  simp only [valid, bounds, Prod.mk.injEq, and_true]
  omega

theorem tailBytes (data : List UInt8) (k last : Nat) (h : 0 < k)
    (large : data.length ≤ last+1) :
    slice data (.suffix k) = slice data (.openEnd (data.length-k)) ∧
    slice data (.suffix k) = slice data (.closed (data.length-k) last) := by
  obtain ⟨_,a,b⟩ := tailForms data.length k last h large
  unfold slice
  exact ⟨by rw [a],by rw [b]⟩

#print axioms tailBytes
#print axioms exactGap
#print axioms successful
#print axioms terminal
end RangeMerge
