namespace Invitation

-- Each nonempty, syntactically valid member is either bare 100-continue
-- or an unsupported expectation. A syntax error aborts outside this fold.
inductive Member where
  | other | bare
  deriving DecidableEq
inductive State where
  | absent | pending | refused
  deriving DecidableEq

def step : State → Member → State
  | .refused, _ | _, .other => .refused
  | _, .bare => .pending

def spec (xs : List Member) : State :=
  if .other ∈ xs then .refused else if xs = [] then .absent else .pending

theorem extend (xs : List Member) (x : Member) :
    step (spec xs) x = spec (xs ++ [x]) := by
  cases x <;> by_cases h : Member.other ∈ xs <;>
    by_cases e : xs = [] <;> simp_all [spec,step]

theorem pending (xs : List Member) :
    spec xs = .pending ↔ xs ≠ [] ∧ ∀ x ∈ xs, x = Member.bare := by
  by_cases h : Member.other ∈ xs
  · simp [spec,h]
    intro _
    exact ⟨.other,h,by decide⟩
  · have allBare : ∀ x ∈ xs, x = Member.bare := by
      intro x hx
      cases x
      · exact (h hx).elim
      · rfl
    by_cases e : xs = [] <;> simp [spec,h,e] <;> exact allBare

def index : State → Nat
  | .absent => 0 | .pending => 1 | .refused => 2

def column : Member → Nat
  | .other => 0 | .bare => 1

def cells := [State.absent,.pending,.refused].flatMap fun s =>
  [Member.other,.bare].map fun m => index (step s m)

end Invitation
