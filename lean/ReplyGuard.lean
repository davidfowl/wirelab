import Policy

-- Ordinary responses only. Switching protocols and successful CONNECT leave
-- this path before the policy is applied. Inputs are syntactically valid.
namespace ReplyGuard

def row (status : Nat) : Nat :=
  if status < 200 ∨ status = 204 then 1 else 0

def column (sized coded : Bool) : Nat :=
  (if sized then 1 else 0) + (if coded then 1 else 0)

def cell (r c : Nat) : Nat :=
  if c = 0 ∨ (r = 0 ∧ c = 1) then 1 else 0

def allowed (status : Nat) (sized coded : Bool) : Prop :=
  (sized = true → 200 ≤ status ∧ status ≠ 204) ∧
  (coded = true → 200 ≤ status ∧ status ≠ 204) ∧
  ¬ (sized = true ∧ coded = true)

theorem agreement (status : Nat) (sized coded : Bool) :
    cell (row status) (column sized coded) = 1 ↔ allowed status sized coded := by
  cases sized <;> cases coded <;> simp [column,cell,row,allowed] <;> omega

-- The bodyless priority alone cannot validate the framing fields.
theorem gap :
    Wire.decide (Wire.responseRole false false 103) .absent .valid = .empty ∧
    ¬ allowed 103 true false := by
  constructor
  · rfl
  · simp [allowed]

theorem metadata (s : Nat) (h : 200 ≤ s) (ne : s ≠ 204) :
    allowed s true false ∧ Wire.decide (Wire.responseRole true false s) .absent .valid = .empty := by
  exact ⟨by simp [allowed,h,ne], Wire.headResponse s (by omega) _ _⟩

end ReplyGuard
#print axioms ReplyGuard.agreement
#print axioms ReplyGuard.gap
#print axioms ReplyGuard.metadata
