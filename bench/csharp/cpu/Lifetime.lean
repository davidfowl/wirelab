import Std

namespace Lifetime

-- Serialize successful completions in driver order. Each of the four
-- sockets contributes a residue from 0 to 99. The close step replaces
-- the socket at its hundredth GET. "others" excludes the selected socket.
inductive Batch (initial : Nat) : Nat → Nat → Nat → Prop
  | start (bound : initial ≤ 396) : Batch initial 0 0 initial
  | reuse {n dials others used : Nat} (prior : Batch initial n dials (others + used))
      (rest : others ≤ 297) (live : used < 99) :
      Batch initial (n+1) dials (others + (used+1))
  | replace {n dials others : Nat} (prior : Batch initial n dials (others + 99))
      (rest : others ≤ 297) :
      Batch initial (n+1) (dials+1) others

theorem balance {initial n dials final : Nat} (h : Batch initial n dials final) :
    initial ≤ 396 ∧ final ≤ 396 ∧ initial + n = 100 * dials + final := by
  induction h with
  | start => omega
  | reuse => omega
  | replace => omega

-- Resetting the dial counter after warmup does not reset socket ages.
theorem rangeAtFortyThousand {initial dials final : Nat}
    (h : Batch initial 40000 dials final) : 397 ≤ dials ∧ dials ≤ 403 := by
  have := balance h
  omega

-- A batch of 100 completions can involve one replacement or none.
-- The placement of work matters even with identical starting ages.
example : 100 / 100 ≠ 0 / 100 + 25 / 100 + 25 / 100 + 50 / 100 := by decide

end Lifetime
