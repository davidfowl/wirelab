import PipelineWrite

namespace DelayedDelivery
open VectoredWrite

-- Given the known end of a bodyless request, model a store that reads its
-- value immediately on reaching that boundary. A chunk can cross the end.
inductive Version where
  | old | new
  deriving DecidableEq, Repr

def observe (remaining : Nat) : List (Nat × Version) → Option Version
  | [] => none
  | (n, v) :: more =>
    if remaining ≤ n then some v else observe (remaining - n) more

def atVersion (v : Version) (counts : List Nat) :=
  counts.map (fun n => (n, v))

-- For one version, only the number delivered matters. The continuation
-- may contain any later deliveries with different versions.
theorem segment (need : Nat) (positive : 0 < need) (v : Version)
    (counts : List Nat) (later : List (Nat × Version)) :
    observe need (atVersion v counts ++ later) =
      if need ≤ counts.sum then some v else observe (need - counts.sum) later := by
  induction counts generalizing need with
  | nil => simp [atVersion, Nat.not_le_of_lt positive]
  | cons n ns ih =>
    change observe need ((n, v) :: (atVersion v ns ++ later)) = _
    rw [observe, List.sum_cons]
    by_cases h : need ≤ n
    · rw [if_pos h, if_pos (by omega)]
    · rw [if_neg h, ih _ (by omega), Nat.sub_sub]
      split <;> split <;> first | rfl | omega

-- Replay the identical prefix with the PUT before or after the last
-- delivery. No ordering fact about the other socket follows from timeout.
theorem twoOrders (need : Nat) (before tail : List Nat)
    (partialHead : before.sum < need) (complete : need ≤ before.sum + tail.sum) :
    observe need (atVersion .old before ++ atVersion .old tail) = some .old ∧
    observe need (atVersion .old before ++ atVersion .new tail) = some .new ∧
    observe need (atVersion .old before) = none := by
  have visible (v : Version) :
      observe need (atVersion .old before ++ atVersion v tail) = some v := by
    rw [segment _ (by omega), if_neg (by omega)]
    have h := segment (need - before.sum) (by omega) v tail []
    rw [if_pos (by omega), List.append_nil] at h
    exact h
  refine ⟨visible .old, visible .new, ?_⟩
  have h := segment need (by omega) .old before []
  rw [if_neg (by omega), List.append_nil, observe] at h
  exact h

-- Relate an accepted sender prefix to the receiver's two visible pieces.
-- Eventual delivery of every acknowledged byte is an explicit hypothesis.
theorem splitPrefix (first rest : Bytes) (counts : List Nat) (visible : Nat)
    (available : visible ≤ counts.sum) :
    (first ++ rest).take visible ++
      ((first ++ rest).drop visible).take (counts.sum - visible) =
    sent first rest 0 counts := by
  rw [PipelineWrite.exactPrefix, List.drop_zero, ← List.take_add, Nat.add_sub_of_le available]

#print axioms segment
#print axioms twoOrders
#print axioms splitPrefix
end DelayedDelivery
