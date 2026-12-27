import Std

namespace Offer

def reserve (observed current : Int) (readable : Bool) : Bool :=
  decide (0 < observed ∧ current = observed) && readable

def charged (balance : Int) (accepted : Bool) := if accepted then balance - 1 else balance

theorem available (seen live : Int) (ready : Bool) (h : reserve seen live ready = true) :
    0 < live ∧ 0 ≤ charged live true := by
  simp [reserve] at h
  simp [charged]
  omega

theorem changed (seen live : Int) (ready : Bool) (h : seen ≠ live) :
    reserve seen live ready = false := by
  simp [reserve, Ne.symm h]

-- Ordinary take_job and the failed-publication path each refund once.
-- A worker already in recv instead removes both a waiter and the job.
theorem refund (live : Int) : charged live true + 1 = live := by
  simp [charged]

theorem worker (waiters jobs : Int) :
    charged (waiters - jobs) true = waiters - 1 - jobs := by
  simp [charged]
  omega

end Offer

def main : IO Unit := do
  for observed in ([-1, 0, 1, 2, 8] : List Int) do
    for pulse in [0:3] do
      for drift in ([-1, 0, 1] : List Int) do
        for closed in [0:2] do
          let live := if observed > 0 then observed + drift else observed
          let offered := Offer.reserve observed live (pulse == 1)
          let sent := offered && closed == 0
          IO.println s!"{if offered then 1 else 0} {Offer.charged live sent} {if sent then 1 else 0} {live}"
