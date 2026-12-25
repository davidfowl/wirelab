import Std

namespace IdleSweep

-- #152. Begin at the oldest eligible slot. The list is ordered by
-- (idle stamp, slot index). Each bit says whether Close would succeed.
-- Assume stable eligibility, order and outcomes, a full listener, a
-- persistent waiter and no outstanding retirement before the first hit.
-- Count polls that actually run. Selection alone does not prove cancellation,
-- admission or a wall-clock deadline.
def selected (advance : Bool) (width : Nat) : Nat → List Bool → Bool
  | 0, _ => false
  | polls + 1, slots =>
      decide (true ∈ slots.take width) ||
        selected advance width polls (if advance then slots.drop width else slots)

-- The watcher can stop earlier, but never needs to probe a larger page.
theorem pageBound (slots : List Bool) (width : Nat) :
    (slots.take width).length ≤ width :=
  List.length_take_le _ _

abbrev Key := Nat × Nat

-- The snapshot order and the watcher's comparison are specified separately.
def older (a b : Key) : Prop :=
  a.1 < b.1 ∨ (a.1 = b.1 ∧ a.2 < b.2)

def afterCursor (last candidate : Key) : Bool :=
  if candidate.1 = last.1 then decide (last.2 < candidate.2)
  else decide (last.1 < candidate.1)

-- The failed page is front followed by last. Even when every stamp ties,
-- scanning strictly after last keeps exactly the unvisited suffix.
theorem cursorSuffix (front : List Key) (last : Key) (rest : List Key)
    (ordered : (front ++ last :: rest).Pairwise older) :
    (front ++ last :: rest).filter (afterCursor last) = rest := by
  obtain ⟨_, tail, cross⟩ := List.pairwise_append.mp ordered
  have skip : front.filter (afterCursor last) = [] := by
    apply List.filter_eq_nil_iff.mpr
    intro k hk
    have h := cross k hk last (by simp)
    unfold older at h
    unfold afterCursor
    split <;> simp <;> omega
  have keep : rest.filter (afterCursor last) = rest := by
    apply List.filter_eq_self.mpr
    intro k hk
    have h := (List.pairwise_cons.mp tail).1 k hk
    unfold older at h
    unfold afterCursor
    split <;> simp <;> omega
  rw [List.filter_append, skip, List.filter_cons, keep]
  simp [afterCursor]

-- Projecting stable Close outcomes gives the drop step used in selected.
theorem cursorDrop (front : List Key) (last : Key) (rest : List Key)
    (ordered : (front ++ last :: rest).Pairwise older) (close : Key → Bool) :
    ((front ++ last :: rest).filter (afterCursor last)).map close =
      ((front ++ last :: rest).map close).drop (front.length + 1) := by
  rw [cursorSuffix front last rest ordered, ← List.map_drop, List.drop_append]
  rfl

-- The C# sort and socket checks remain assumptions, exercised separately
-- by the listener schedules.
theorem coverage (width polls : Nat) (slots : List Bool) :
    selected true width polls slots = true ↔ true ∈ slots.take (polls * width) := by
  induction polls generalizing slots with
  | zero => simp [selected]
  | succ polls ih =>
    rw [Nat.succ_mul, Nat.add_comm (polls * width), List.take_add, List.mem_append]
    simp only [selected, Bool.or_eq_true, decide_eq_true_eq, if_true, ih]

-- The bound is ceil(length / width), including a partial final page.
theorem progress (width : Nat) (positive : 0 < width) (slots : List Bool)
    (canClose : true ∈ slots) :
    selected true width ((slots.length + width - 1) / width) slots = true := by
  have fits : slots.length ≤ (slots.length + width - 1) / width * width := by
    rw [Nat.mul_comm]
    have := Nat.div_add_mod (slots.length + width - 1) width
    have := Nat.mod_lt (slots.length + width - 1) positive
    omega
  rw [coverage, List.take_of_length_le fits]
  exact canClose

-- Old policy: retry the same 32 readable peers forever. Slot 33 is idle.
def blockedPage := List.replicate 32 false ++ [true]

theorem oldRule (polls : Nat) : selected false 32 polls blockedPage = false := by
  induction polls with
  | zero => rfl
  | succ polls ih =>
    have miss : decide (true ∈ blockedPage.take 32) = false := by decide
    simp [selected, miss, ih]

theorem secondPoll : selected true 32 1 blockedPage = false ∧
    selected true 32 2 blockedPage = true := by decide

#print axioms pageBound
#print axioms cursorSuffix
#print axioms cursorDrop
#print axioms coverage
#print axioms progress
#print axioms oldRule
#print axioms secondPoll
end IdleSweep
