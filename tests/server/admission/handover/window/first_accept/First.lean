import Std

namespace First

-- A live incumbent in every place must receive its last suffix
-- before a newcomer can take that place. The slots are finite but
-- the proof is independent of the number of workers.
theorem occupied {n : Nat} (place : Fin n) (suffix : Fin n → Nat)
    (start limit took accepted visit received : Nat)
    (active : ∀ i, start + limit ≤ suffix i)
    (released : suffix place ≤ took)
    (a : took ≤ accepted) (w : accepted ≤ visit) (r : visit ≤ received) :
    limit ≤ received - start := by
  have full := active place
  omega

-- Fix a client's first follow-up start and measured sleep intervals.
-- Removing every exchange and all work between sleeps can only advance
-- its last suffix. The client's sleep after that suffix is excluded.
def asleep : List (Nat × Nat) → Nat
  | [] => 0
  | (a,b) :: rest => b - a + asleep rest

def orderedSleeps (first last : Nat) : List (Nat × Nat) → Prop
  | [] => first ≤ last
  | (a,b) :: rest => first ≤ a ∧ a ≤ b ∧ orderedSleeps b last rest

theorem sleepFloor (first last : Nat) (xs : List (Nat × Nat))
    (h : orderedSleeps first last xs) : first + asleep xs ≤ last := by
  induction xs generalizing first with
  | nil => simpa [orderedSleeps, asleep] using h
  | cons pair rest ih =>
    rcases pair with ⟨a,b⟩
    simp only [orderedSleeps] at h
    have := ih b h.2.2
    simp only [asleep]
    omega

-- The projected schedule can rule out the target even without
-- assigning any elapsed time to processing the preceding exchanges.
theorem sleepMiss {n : Nat} (place : Fin n) (first suffix : Fin n → Nat)
    (pauses : Fin n → List (Nat × Nat)) (start limit took accepted visit received : Nat)
    (order : ∀ i, orderedSleeps (first i) (suffix i) (pauses i))
    (late : ∀ i, start + limit ≤ first i + asleep (pauses i))
    (released : suffix place ≤ took)
    (a : took ≤ accepted) (w : accepted ≤ visit) (r : visit ≤ received) :
    limit ≤ received - start :=
  occupied place suffix start limit took accepted visit received
    (fun i => Nat.le_trans (late i) (sleepFloor _ _ _ (order i))) released a w r

def lower (queued took : Nat) := took - queued

-- A write can return before or after the successful accept. Only
-- positive time before the beginning of that call is charged here.
theorem bound (queued took call accepted : Nat)
    (a : took ≤ call) (b : call ≤ accepted) :
    lower queued took ≤ call - queued ∧ call - queued ≤ accepted - queued := by
  unfold lower
  omega

theorem debit (start accepted visit received : Nat)
    (a : start ≤ accepted) (w : accepted ≤ visit) (r : visit ≤ received) :
    received - start = (accepted - start) + (visit - accepted) + (received - visit) := by
  omega

-- Both a successful replacement and a failed reuse can happen
-- before the client resumes. A late replacement does not imply
-- that the old occupant survived until the requested wake.
theorem alreadyReused (left took accepted wake send : Nat)
    (free : left ≤ took) (next : took ≤ accepted)
    (seen : accepted < wake) (schedule : wake ≤ send) : left < send := by
  omega

end First

def main (args : List String) : IO Unit := do
  for line in args do
    let [start, queued, took, accepted, visit, received] := (line.splitOn ",").map String.toNat!
      | throw (IO.userError "missing clock")
    if !(start ≤ queued && queued ≤ received && start ≤ accepted && took ≤ accepted &&
        accepted ≤ visit && visit ≤ received) then
      throw (IO.userError "clock order")
    IO.println s!"{First.lower queued took} {accepted-start} {visit-accepted} {received-visit}"
