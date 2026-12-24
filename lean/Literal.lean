import Std

namespace Literal
-- ASCII octets strictly inside brackets. IPv6 is a separate alternative.
def hex (b : Nat) : Bool :=
  (48 ≤ b && b ≤ 57) || (65 ≤ b && b ≤ 70) || (97 ≤ b && b ≤ 102)
def allowed (b : Nat) : Bool :=
  (48 ≤ b && b ≤ 57) || (65 ≤ b && b ≤ 90) || (97 ≤ b && b ≤ 122) ||
  ("-._~!$&'()*+,;=:".toList.map Char.toNat).contains b

inductive State where
  | start | version | digits | address | body | dead
  deriving DecidableEq
open State

def step : State → Nat → State
  | start,b => if b = 118 ∨ b = 86 then version else dead
  | version,b => if hex b then digits else dead
  | digits,b => if hex b then digits else if b = 46 then address else dead
  | address,b | body,b => if allowed b then body else dead
  | dead,_ => dead

def run (q : State) (xs : List Nat) := xs.foldl step q
theorem segment (q : State) (xs ys : List Nat) :
    run q (xs ++ ys) = run (run q xs) ys := List.foldl_append

@[simp] theorem stopped (xs : List Nat) : run dead xs = dead := by
  induction xs <;> simp_all [run,step]

theorem tailBody (xs : List Nat) :
    run body xs = body ↔ ∀ b ∈ xs, allowed b = true := by
  induction xs with
  | nil => simp [run]
  | cons b bs ih =>
    change run (step body b) bs = body ↔ _
    by_cases h : allowed b = true <;> simp [step,h,ih]

theorem addressBody (xs : List Nat) :
    run address xs = body ↔ xs ≠ [] ∧ ∀ b ∈ xs, allowed b = true := by
  cases xs with
  | nil => simp [run]
  | cons b bs =>
    change run (step address b) bs = body ↔ _
    by_cases h : allowed b = true <;> simp [step,h,tailBody]

-- Grammar given as concatenation, independent of scanner state.
def suffix (xs : List Nat) : Prop :=
  ∃ ds rest, xs = ds ++ 46 :: rest ∧ (∀ d ∈ ds, hex d = true) ∧
    rest ≠ [] ∧ ∀ b ∈ rest, allowed b = true

theorem uncons (b : Nat) (bs : List Nat) :
    suffix (b::bs) ↔
      (b = 46 ∧ bs ≠ [] ∧ ∀ c ∈ bs, allowed c = true) ∨
      (hex b = true ∧ suffix bs) := by
  constructor
  · rintro ⟨ds,rest,e,h,t⟩
    cases ds with
    | nil => simp only [List.nil_append,List.cons.injEq] at e; exact .inl ⟨e.1,e.2.symm ▸ t⟩
    | cons d ds =>
      simp only [List.cons_append,List.cons.injEq] at e
      obtain ⟨rfl,eq⟩ := e
      exact .inr ⟨h b (by simp),ds,rest,eq,fun x hx => h x (by simp [hx]),t⟩
  · rintro (⟨rfl,t⟩ | ⟨h,ds,rest,rfl,hd,t⟩)
    · exact ⟨[],bs,rfl,by simp,t⟩
    · exact ⟨b::ds,rest,rfl,by simp [h]; exact hd,t⟩

theorem afterDigit (xs : List Nat) : run digits xs = body ↔ suffix xs := by
  induction xs with
  | nil => simp [run,suffix]
  | cons b bs ih =>
    change run (step digits b) bs = body ↔ _
    rw [uncons]
    by_cases dot : b = 46
    · subst b
      have h : hex 46 = false := rfl
      simp [step,h,addressBody]
    · by_cases h : hex b = true <;> simp [step,h,dot,ih]

def grammar : List Nat → Prop
  | v::d::xs => (v = 118 ∨ v = 86) ∧ hex d = true ∧ suffix xs
  | _ => False

theorem exactSyntax (xs : List Nat) : run start xs = body ↔ grammar xs := by
  match xs with
  | [] => simp [run,grammar]
  | [v] => simp [run,step,grammar]; split <;> simp
  | v::d::xs =>
    change run (step (step start v) d) xs = body ↔ _
    by_cases h : v = 118 ∨ v = 86 <;> by_cases g : hex d = true <;>
      simp [step,h,g,grammar,afterDigit]

#print axioms exactSyntax
#print axioms segment
end Literal
