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
