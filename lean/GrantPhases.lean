import BloodGrant
import CountBytes
namespace GrantPhases
open BloodGrant

-- Model of the two Blood loops for a pending nonempty POST. Acceptance
-- here means reaching the 200 body reader. A failed head read ends the list.
def afterGrant (count : Nat) : List Nat → Bool
  | [] => false
  | s :: xs =>
    if count > BloodGrantBytes.quota then false
    else if step true s count = some 2 then s == 200
    else afterGrant (count+1) xs

def pending (count : Nat) : List Nat → Bool
  | [] => false
  | s :: xs =>
    if count > BloodGrantBytes.quota then false
    else if step false s count = some 2 then false
    else if step false s count = some 1 then afterGrant (if savedCount then count+1 else 0) xs
    else pending (count+1) xs

-- Independent whole-list policy. 101 ends the HTTP exchange here.
def interim (s : Nat) : Bool := decide (s = 100 ∨ (102 ≤ s ∧ s < 200))
def accepted (granted : Bool) (count : Nat) (xs : List Nat) : Prop :=
  count + (xs.takeWhile interim).length ≤ 16 ∧
  (granted = true ∨ 100 ∈ xs.takeWhile interim) ∧
  (xs.dropWhile interim).head? = some 200

theorem both (xs : List Nat) (n : Nat) :
    (afterGrant n xs = true ↔ accepted true n xs) ∧
    (pending n xs = true ↔ accepted false n xs) := by
  induction xs generalizing n with
  | nil => simp [afterGrant,pending,accepted]
  | cons s xs ih =>
    have post := (ih (n+1)).1
    have pre := (ih (n+1)).2
    unfold accepted at *
    by_cases late : n > 16
    · simp [afterGrant,pending,savedCount,BloodGrantBytes.quota,late]
      all_goals omega
    by_cases grant : s = 100
    · subst s
      by_cases last : n = 16
      · subst n
        simp [afterGrant,pending,savedCount,step,BloodGrantBytes.quota,index,BloodGrantBytes.grant,
          BloodGrantBytes.cells,interim,List.takeWhile,List.dropWhile]
        omega
      · have live : n < 16 := by omega
        simp [afterGrant,pending,savedCount,step,BloodGrantBytes.quota,index,BloodGrantBytes.grant,
          BloodGrantBytes.cells,late,Nat.not_le.mpr live,List.takeWhile,List.dropWhile,
          show interim 100 = true by rfl,post,Nat.add_comm,Nat.add_left_comm,Nat.add_assoc]
    by_cases hint : 102 ≤ s ∧ s < 200
    · have notFinal : s ≠ 200 := by omega
      have info : interim s = true := by simp [interim,hint]
      by_cases last : n = 16
      · subst n
        simp [afterGrant,pending,savedCount,step,BloodGrantBytes.quota,notFinal,Ne.symm notFinal,
          List.takeWhile,List.dropWhile,info]
        omega
      · have live : n < 16 := by omega
        simp [afterGrant,pending,savedCount,step,BloodGrantBytes.quota,index,BloodGrantBytes.grant,
          BloodGrantBytes.firstHint,BloodGrantBytes.firstFinal,grant,Ne.symm grant,hint,
          BloodGrantBytes.cells,late,Nat.not_le.mpr live,List.takeWhile,List.dropWhile,
          info,post,pre,Nat.add_comm,Nat.add_left_comm,Nat.add_assoc]
    · have stop : interim s = false := by simp [interim,grant,hint]
      have valid : n ≤ 16 := by omega
      simp [afterGrant,pending,savedCount,step,BloodGrantBytes.quota,index,BloodGrantBytes.grant,
        BloodGrantBytes.firstHint,BloodGrantBytes.firstFinal,grant,hint,BloodGrantBytes.cells,
        late,List.takeWhile,List.dropWhile,stop,valid]
      all_goals split <;> simp_all

#print axioms both
end GrantPhases

namespace GrantPhases
-- Fifteen 103s then a 100 exhaust the budget. The next 103 must
-- prevent a later 200 from reaching the body reader.
theorem resetCount :
    pending 0 (List.replicate 15 103 ++ [100,103,200]) = false ∧
    afterGrant 16 [103,200] = false ∧ afterGrant 0 [103,200] = true := by
  exact ⟨rfl,rfl,rfl⟩
#print axioms resetCount
end GrantPhases
