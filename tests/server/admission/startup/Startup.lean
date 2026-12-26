import Std

namespace Startup

-- A completed finite history with B's one callback (none) inserted after
-- p of A's n callbacks (some 1, ..., some n). The trace abstracts from
-- sockets, timing, and how the scheduler picked p. In particular it does
-- not assume that returning from ListenAsync is itself a dispatch event.
def history (n p : Nat) : List (Option Nat) :=
  (List.range' 1 p).map some ++ [none] ++ (List.range' (1 + p) (n - p)).map some

private theorem recover (xs : List Nat) : (xs.map some).filterMap id = xs := by
  induction xs <;> simp_all

-- Every finite prefix, including the whole pipeline, admits an ordered
-- completion. B occurs at index p and there are exactly n other entries.
theorem orderedPrefix (n p : Nat) (h : p ≤ n) :
    (history n p).filterMap id = List.range' 1 n ∧
    (history n p).length = n + 1 ∧ (history n p)[p]? = some none := by
  unfold history
  rw [List.append_assoc]
  refine ⟨?_, ?_, ?_⟩
  · rw [List.filterMap_append, List.filterMap_append, recover, recover]
    simp only [List.filterMap_cons, id_eq, List.filterMap_nil, List.nil_append]
    rw [List.range'_append_1, Nat.add_sub_of_le h]
  · simp only [List.length_append, List.length_map, List.length_range', List.length_cons,
               List.length_nil]
    omega
  · rw [List.getElem?_append_right (by simp)]
    simp

-- The abstract history admits arbitrarily long finite prefixes. The real
-- server has a per-connection request quota. A two-request example already
-- contradicts a one-turn premise derived solely from per-peer order.
theorem longer (bound : Nat) :
    ∃ n p, bound < p ∧ (history n p)[p]? = some none ∧
      (history n p).filterMap id = List.range' 1 n := by
  have facts := orderedPrefix (bound + 1) (bound + 1) (by omega)
  exact ⟨bound + 1, bound + 1, by omega, facts.2.2, facts.1⟩

inductive Mode where
  | ordinary | inlineAll | held | stop | slots

-- Replay callback counts, allowing an earlier incomplete accept or read.
-- In held mode A1 cannot finish until B replies and the listener returns.
-- In stop mode A1 cancels before the next accept, so atB=0 is a sentinel.
-- The slots control additionally checks a third queued peer in the driver.
abbrev Observed (mode : Mode) (requests atB atReturn totalA totalB : Nat) : Prop :=
  1 ≤ requests ∧ requests ≤ 100 ∧ atB ≤ totalA ∧ atReturn ≤ totalA ∧
  totalA = requests ∧
    match mode with
    | .ordinary => totalB = 1
    | .inlineAll => totalB = 1 ∧ atB = requests ∧ atReturn = requests
    | .held => totalB = 1 ∧ atB ≤ 1 ∧ atReturn ≤ 1
    | .stop => requests = 1 ∧ totalB = 0 ∧ atB = 0
    | .slots => requests = 1 ∧ totalB = 1

-- A compatible order exists for any non-stop observation. This does not
-- reconstruct an actual history, prove fairness, or check the reply bytes.
theorem compatible {mode : Mode} {n p r a b : Nat}
    (obs : Observed mode n p r a b) (served : b = 1) :
    (history n p).filterMap id = List.range' 1 n ∧
    (history n p).length = a + b ∧ (history n p)[p]? = some none := by
  obtain ⟨_, _, le, _, rfl, _⟩ := obs
  subst b
  exact orderedPrefix _ _ le

example : Observed .inlineAll 99 99 99 99 1 := by decide
example : Observed .ordinary 16 12 5 16 1 := by decide
example : ¬ Observed .held 16 2 1 16 1 := by decide
example : ¬ Observed .stop 1 0 1 1 1 := by decide

#print axioms orderedPrefix
#print axioms longer
#print axioms compatible
end Startup
