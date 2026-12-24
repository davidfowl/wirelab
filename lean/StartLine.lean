import Std
namespace StartLine

-- Version syntax and version policy are separate. Each component is one digit.
def version (major minor : Nat) :=
  if major ≠ 1 then 505 else if minor = 0 then 400 else 0

def cells := (List.range 100).map fun i => version (i / 10) (i % 10)

def combine (a b c : Nat) := a * 100 + b * 10 + c
def digits (n : Nat) := [48 + n / 100, 48 + n / 10 % 10, 48 + n % 10]

-- Independent decimal reader. The third digit can be followed only by SP.
def parse (f : Nat → Nat → Nat → Nat) : List Nat → Option (Nat × List Nat)
  | a :: b :: c :: 32 :: reason =>
    if 48 ≤ a ∧ a ≤ 57 ∧ 48 ≤ b ∧ b ≤ 57 ∧ 48 ≤ c ∧ c ≤ 57 then
      let n := f (a-48) (b-48) (c-48)
      if 100 ≤ n ∧ n ≤ 599 then some (n,reason) else none
    else none
  | _ => none

def grammar (src : List Nat) (n : Nat) (reason : List Nat) :=
  100 ≤ n ∧ n ≤ 599 ∧ src = digits n ++ 32 :: reason

theorem roundTrip (n : Nat) (reason : List Nat) (lo : 100 ≤ n) (hi : n ≤ 599) :
    parse combine (digits n ++ 32 :: reason) = some (n,reason) := by
  simp only [digits,List.cons_append,List.nil_append,parse,combine]
  split
  · split
    · congr 2; omega
    · omega
  · omega

theorem exact (src reason : List Nat) (n : Nat) :
    parse combine src = some (n,reason) ↔ grammar src n reason := by
  constructor
  · intro h
    unfold parse at h
    split at h
    next a b c rest =>
      split at h
      · dsimp only at h
        split at h
        · simp only [Option.some.injEq,Prod.mk.injEq] at h
          obtain ⟨rfl,rfl⟩ := h
          simp only [grammar,digits,List.cons_append,List.nil_append,List.cons.injEq,combine]
          unfold combine at *
          refine ⟨?_,?_,?_,?_,?_,trivial⟩ <;> omega
        · contradiction
      · contradiction
    next => contradiction
  · rintro ⟨lo,hi,rfl⟩
    exact roundTrip n reason lo hi

theorem classOf (a b c : Nat) (hb : b < 10) (hc : c < 10) :
    combine a b c / 100 = a := by unfold combine; omega

#print axioms exact
#print axioms classOf
end StartLine
