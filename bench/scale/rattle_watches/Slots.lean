import Std

-- At stable boundaries one unused slot belongs to a room with space.
theorem sibling (a b x y : Nat) (full : x = a)
    (spare : x + y < a + b) : y < b := by omega

-- No aggregate increase in request workers, connections or pending output.
theorem partition (n cap : Nat)
    (rooms : n = 1 ∨ n = 2 ∨ n = 4 ∨ n = 8) (size : cap = 512 ∨ cap = 1024) :
    n * (8 / n) = 8 ∧ n * (cap / n) = cap ∧
    n * (134217728 / n) = 134217728 := by
  rcases rooms with h|h|h|h <;> rcases size with s|s <;> subst n cap <;> decide

-- A common clock is needed to compare these stamps. The route picks
-- another room only for a strictly smaller minimum. Missing candidates
-- carry the sentinel u64::MAX until the final eligibility check.
def choose (localStamp sibling : Nat) : Nat :=
  if sibling < localStamp then sibling else localStamp

theorem oldest (here there : Nat) (locals siblings : List Nat)
    (a : ∀ x ∈ locals, here ≤ x)
    (b : ∀ x ∈ siblings, there ≤ x) :
    ∀ x ∈ locals ++ siblings, choose here there ≤ x := by
  intro x inUnion
  rw [List.mem_append] at inUnion
  unfold choose
  rcases inUnion with hl|hr
  · specialize a x hl
    split <;> omega
  · specialize b x hr
    split <;> omega

-- Bound requested deferrals in an uninterrupted sequence of attempts.
-- A true flag means the next turn skips the hint regardless of skew.
def pauses : List Bool → Bool → Nat
  | [], _ => 0
  | want :: turns, skip =>
    if want && !skip then 1 + pauses turns true else pauses turns false

theorem bounded (turns : List Bool) (skip : Bool) :
    2 * pauses turns skip ≤ turns.length + (if skip then 0 else 1) := by
  induction turns generalizing skip with
  | nil => simp [pauses]
  | cons want rest ih =>
    have yes := ih true
    have no := ih false
    cases want <;> cases skip <;> simp [pauses] at * <;> omega

-- Requested storage in 512-byte readers on charged slots only.
theorem readerBytes (served cap : Nat) (openLimit : served ≤ cap)
    (configured : cap = 512 ∨ cap = 1024) :
    512 * served ≤ 524288 := by omega

-- All rooms at the limit. Occupied slots include peers still draining.
-- Excludes accepted sockets in flight before locking the room.
theorem staged (rooms pending promised slots : Nat)
    (heldCap : pending ≤ 16 * rooms) (drainCap : promised ≤ 16 * rooms)
    (charged : slots ≤ 512) :
    slots + pending + promised ≤ 512 + 32 * rooms := by omega
