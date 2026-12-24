import Std
namespace Sections

-- A field's measured length excludes the CRLF. Start lines are charged
-- against the head separately. Trailers begin with the full byte budget.
structure Budget where
  bytes : Nat
  slots : Nat

def debit (b : Budget) (width : Nat) : Option Budget :=
  if width ≤ 8192 ∧ width+2 ≤ b.bytes ∧ 0 < b.slots then
    some ⟨b.bytes-(width+2), b.slots-1⟩
  else none

def feed (b : Option Budget) (xs : List Nat) :=
  xs.foldl (fun state n => state.bind (fun q => debit q n)) b

def finish (b : Option Budget) : Bool :=
  match b with
  | none => false
  | some q => decide (2 ≤ q.bytes)

def fits (b : Budget) (xs : List Nat) : Prop :=
  (∀ n ∈ xs, n ≤ 8192) ∧ xs.length ≤ b.slots ∧
  xs.sum + 2 * xs.length + 2 ≤ b.bytes

theorem splitAtLine (b : Option Budget) (xs ys : List Nat) :
    feed b (xs ++ ys) = feed (feed b xs) ys := List.foldl_append

theorem sticky (xs : List Nat) : feed none xs = none := by
  induction xs with
  | nil => rfl
  | cons _ _ ih => exact ih

theorem exactCharge (b : Budget) (xs : List Nat) :
    finish (feed (some b) xs) = true ↔ fits b xs := by
  induction xs generalizing b with
  | nil => simp [feed,finish,fits]
  | cons x xs ih =>
    change finish (feed (debit b x) xs) = true ↔ _
    unfold debit
    split
    · rw [ih]
      simp only [fits,List.forall_mem_cons,List.sum_cons,List.length_cons]
      constructor
      · rintro ⟨all,h,k⟩
        exact ⟨⟨by omega,all⟩,by omega,by omega⟩
      · rintro ⟨⟨_,all⟩,h,k⟩
        exact ⟨all,by omega,by omega⟩
    · rw [sticky]
      simp only [finish,Bool.false_eq_true, false_iff, fits,List.forall_mem_cons,List.sum_cons,List.length_cons]
      rintro ⟨⟨h,_⟩,p,q⟩
      omega

private theorem sumAppend (xs ys : List Nat) : (xs ++ ys).sum = xs.sum + ys.sum := by
  induction xs with
  | nil => simp
  | cons _ _ ih => simp [ih,Nat.add_assoc]

theorem noRecovery (b : Budget) (xs ys : List Nat) (bad : ¬fits b xs) :
    finish (feed (some b) (xs ++ ys)) = false := by
  apply Bool.eq_false_iff.mpr
  rw [Ne,exactCharge]
  intro ok
  apply bad
  obtain ⟨h,p,q⟩ := ok
  rw [List.length_append] at p
  rw [sumAppend,List.length_append] at q
  exact ⟨fun n hn => h n (List.mem_append_left _ hn),by omega,by omega⟩

end Sections
#print axioms Sections.exactCharge
#print axioms Sections.noRecovery
