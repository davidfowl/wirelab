namespace Retirement

-- Terminal attempts on a busy HTTP exchange. A sampled cancellation
-- prevents the transfer attempt. A later release still has to claim it.
inductive Claim where
  | release
  | transfer (stopped : Bool)
  deriving DecidableEq

inductive Owner where
  | cleanup
  | protocol
  deriving DecidableEq

def eligible : Claim → Option Owner
  | .release => some .cleanup
  | .transfer true => none
  | .transfer false => some .protocol

-- Independent specification. The earliest eligible claimant wins.
def winners (claims : List Claim) : List Owner :=
  ((claims.filterMap eligible).take 1)

-- Parameters read from the two terminal paths in the Release assembly.
-- Assume atomic Exchange and CompareExchange return their previous value.
structure Layout where
  disposeTo : Nat
  skipAt : Nat
  transferTo : Nat
  compare : Nat
  reportAt : Nat

def step (c : Layout) (state : Nat) : Claim → Nat × Option Owner
  | .release => (c.disposeTo, if state = c.skipAt then none else some .cleanup)
  | .transfer true => (state, none)
  | .transfer false =>
      (if state = c.compare then c.transferTo else state,
       if state = c.reportAt then some .protocol else none)

def run (c : Layout) (state : Nat) : List Claim → List Owner
  | [] => []
  | claim :: more =>
    let (next, owner) := step c state claim
    owner.toList ++ run c next more

-- Only the two states reachable during terminal ownership arbitration.
def Valid (c : Layout) : Prop :=
  step c 1 .release = (2, some .cleanup) ∧
  step c 1 (.transfer false) = (2, some .protocol) ∧
  step c 2 .release = (2, none) ∧
  step c 2 (.transfer false) = (2, none)

theorem closed (c : Layout) (h : Valid c) (xs : List Claim) : run c 2 xs = [] := by
  induction xs with
  | nil => rfl
  | cons a xs ih =>
    cases a with
    | release => simp [run, h.2.2.1, ih]
    | transfer b =>
      cases b
      · simp [run, h.2.2.2, ih]
      · exact ih

theorem firstOwner (c : Layout) (h : Valid c) (xs : List Claim) :
    run c 1 xs = winners xs := by
  induction xs with
  | nil => rfl
  | cons a xs ih =>
    cases a with
    | release => simp [run, h.1, closed c h, winners, eligible]
    | transfer b =>
      cases b
      · simp [run, h.2.1, closed c h, winners, eligible]
      · simpa [winners, eligible] using ih

theorem uniqueOwner (c : Layout) (h : Valid c) (xs : List Claim) :
    (run c 1 xs).length ≤ 1 := by
  rw [firstOwner c h, winners, List.length_take]
  exact Nat.min_le_left _ _

theorem cancelled (c : Layout) (h : Valid c) (xs : List Claim) :
    run c 1 (.transfer true :: .release :: xs) = [.cleanup] := by
  rw [firstOwner c h]
  simp [winners, eligible]

#print axioms firstOwner
#print axioms uniqueOwner
#print axioms cancelled
end Retirement
