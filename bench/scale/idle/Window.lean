import Std

namespace IdleWindow

-- Client observations on a common clock. Neither timestamp measures
-- when the server starts or stops waiting for the next request.
structure Peer where
  warmChecked : Nat
  writeStart : Nat

def gap (p : Peer) : Nat := p.writeStart - p.warmChecked

def encloses (start stop : Nat) (p : Peer) : Prop :=
  p.warmChecked ≤ start ∧ stop ≤ p.writeStart

-- The check on shortest_gap_ns in report.py follows from the barriers.
theorem shortest (peers : List Peer) (start stop duration : Nat)
    (ordered : start ≤ stop)
    (quiet : ∀ p ∈ peers, encloses start stop p)
    (minimum : (peers.map gap).min? = some duration) :
    stop - start ≤ duration := by
  have mem := ((List.min?_eq_some_iff (by intros; omega) (by intros; omega)
    (by intros; omega)).mp minimum).1
  obtain ⟨p, hp, rfl⟩ := List.mem_map.mp mem
  obtain ⟨before, after⟩ := quiet p hp
  unfold gap
  omega

-- Seconds. Both peers share [9,11] and start their next write at 12.
-- Only the older peer exceeds ten seconds since its warm reply check.
theorem differentAges :
    let older : Peer := ⟨0, 12⟩
    let recent : Peer := ⟨8, 12⟩
    encloses 9 11 older ∧ encloses 9 11 recent ∧
    gap older > 10 ∧ gap recent < 10 := by simp [encloses, gap]

end IdleWindow
