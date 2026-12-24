import Sections
import StrictLine

namespace SectionWire
open StrictLine

-- Raw lines before field-name checks and OWS removal. The empty line
-- terminates the section and cannot also be represented as a field.
def encode : List Bytes → Bytes
  | [] => [13,10]
  | x::xs => x ++ [13,10] ++ encode xs

def valid (lines : List Bytes) :=
  ∀ x ∈ lines, x ≠ [] ∧ ∀ b ∈ x, allowed b

def scan (f : Table) (budget : Nat) (src : Bytes) :=
  if budget < 2 then none else
  match feed f (min 8192 (budget-2)) (.scan []) src with
  | .done line tail => some (line,tail)
  | _ => none

theorem scanIff (f : Table) (eq : f = decision) (budget : Nat) (src line tail : Bytes) :
    scan f budget src = some (line,tail) ↔
      grammar 8192 src line tail ∧ line.length + 2 ≤ budget := by
  subst f
  unfold scan
  split
  · simp; omega
  next h =>
    have result : (match feed decision (min 8192 (budget-2)) (.scan []) src with
        | .done x y => some (x,y)
        | _ => none) = some (line,tail) ↔
      feed decision (min 8192 (budget-2)) (.scan []) src = .done line tail := by
        cases feed decision (min 8192 (budget-2)) (.scan []) src <;> simp
    rw [result,StrictLine.exact]
    simp only [grammar,Nat.le_min]
    constructor
    · rintro ⟨a,⟨b,c⟩,d⟩
      exact ⟨⟨a,b,d⟩,by omega⟩
    · rintro ⟨⟨a,b,d⟩,c⟩
      exact ⟨a,⟨b,by omega⟩,d⟩

def parse (f : Table) : Nat → Nat → Bytes → Option (List Bytes × Bytes)
  | 0, _, _ => none
  | fuel+1, budget, src =>
    match scan f budget src with
    | none => none
    | some ([],rest) => some ([],rest)
    | some (b::bs,rest) =>
      (parse f fuel (budget - ((b::bs).length+2)) rest).map
        (fun p => ((b::bs)::p.1,p.2))

theorem empty (f slots budget src tail) :
    parse f (slots+1) budget src = some ([],tail) ↔ scan f budget src = some ([],tail) := by
  rw [parse]
  cases scan f budget src with
  | none => simp
  | some p =>
    rcases p with ⟨l,t⟩
    cases l <;> simp [Option.map_eq_some]

private theorem mapped {α β : Type} (g : α → β) (o : Option α) (b : β) :
    o.map g = some b ↔ ∃ a, o = some a ∧ g a = b := by
  cases o <;> simp

theorem more (f slots budget src x xs tail) :
    parse f (slots+1) budget src = some (x::xs,tail) ↔
    x ≠ [] ∧ ∃ rest, scan f budget src = some (x,rest) ∧
      parse f slots (budget-(x.length+2)) rest = some (xs,tail) := by
  rw [parse]
  cases scan f budget src with
  | none => simp
  | some p =>
    rcases p with ⟨l,t⟩
    cases l with
    | nil => cases x <;> simp
    | cons a as =>
      simp only [mapped,Prod.mk.injEq,List.cons.injEq,Option.some.injEq]
      constructor
      · rintro ⟨⟨ys,r⟩,eq,⟨rfl,rfl⟩,rfl⟩
        exact ⟨by simp,t,⟨rfl,rfl⟩,eq⟩
      · rintro ⟨_,r,⟨rfl,rfl⟩,h⟩
        exact ⟨(xs,tail),h,⟨rfl,rfl⟩,rfl⟩

theorem exact (f : Table) (eq : f = decision) (slots budget : Nat)
    (src : Bytes) (lines : List Bytes) (tail : Bytes) :
    parse f (slots+1) budget src = some (lines,tail) ↔
    src = encode lines ++ tail ∧ valid lines ∧
      Sections.fits ⟨budget,slots⟩ (lines.map List.length) := by
  induction lines generalizing slots budget src with
  | nil =>
    rw [empty,scanIff f eq]
    simp [encode,valid,grammar,Sections.fits]
  | cons x xs ih =>
    rw [more]
    cases slots with
    | zero => simp [parse,Sections.fits]
    | succ n =>
      simp only [encode, List.map_cons, Sections.fits,valid,
        List.forall_mem_cons,List.length_cons,List.sum_cons,List.length_map]
      constructor
      · rintro ⟨nonempty,rest,h,q⟩
        obtain ⟨⟨srcEq,bound,chars⟩,charge⟩ := (scanIff f eq _ _ _ _).mp h
        obtain ⟨wire,ok,fit⟩ := (ih n _ _).mp q
        simp only [Sections.fits,List.length_map] at fit
        exact ⟨by rw [srcEq,wire,List.append_assoc (x ++ [13,10])],
          ⟨⟨nonempty,chars⟩,ok⟩,⟨bound,fit.1⟩,by omega,by omega⟩
      · rintro ⟨wire,⟨⟨ne,chars⟩,ok⟩,⟨bound,widths⟩,slotsFit,cost⟩
        refine ⟨ne,encode xs ++ tail,(scanIff f eq _ _ _ _).mpr ?_,(ih n _ _).mpr ?_⟩
        · exact ⟨⟨by rw [wire,List.append_assoc (x ++ [13,10])],bound,chars⟩,by omega⟩
        · refine ⟨rfl,ok,?_⟩
          simp only [Sections.fits,List.length_map]
          exact ⟨widths,by omega,by omega⟩
#print axioms exact
end SectionWire
