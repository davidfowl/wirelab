import Std

namespace ReaderClock

-- Issue #277, conformance/shutdown.py. Units are tenths of a millisecond
-- on one monotonic timeline. The example uses the displayed offset as an
-- exact input. It does not reconstruct the original, rounded clock samples.
abbrev budget := 24000
abbrev age := 12000
abbrev grace := 18000
abbrev early := 500
abbrev tolerance := 3000

-- reader_barrier and check_reader_windows. "first" is the time the harness
-- saw the first read succeed. "draining" is the stop acknowledgement delay.
def separated (sent first younger stop draining : Nat) : Prop :=
  sent ≤ first ∧ first ≤ younger ∧ sent + age ≤ younger ∧ younger ≤ stop ∧
  stop + early < sent + budget ∧
  first + budget + tolerance + early < stop + grace ∧
  stop + grace + draining + tolerance < younger + budget

-- The old body clock starts between sent and first and never resets.
-- Assume a timeout of this reader, followed by a matching host report.
-- "observed" is sampled after consuming the report and checking socket EOF.
-- The final interval includes transport and scheduling as well as client work.
def compatible (due completed report observed : Nat) : Prop :=
  due ≤ completed ∧ completed ≤ report ∧ report ≤ observed

-- staggered_result.fail uses a strict cutoff. Both histories violate it.
-- In one, the server reports at the actual deadline. In the other, even
-- server completion misses the observer cutoff, with only one tick left.
theorem ambiguous (due upper observed : Nat) (bounded : due ≤ upper)
    (offset : upper + 4220 ≤ observed) :
    upper + tolerance < observed ∧
    compatible due due due observed ∧
    ∃ late, upper + tolerance < late ∧ compatible due late late observed ∧
      late + 1 = observed := by
  unfold tolerance
  refine ⟨by omega, ?_, observed - 1, by omega, ?_, by omega⟩ <;>
    unfold compatible <;> omega

-- Illustrative setup in ms: send at 0, first at 10, younger at 1210,
-- stop at 1220, acknowledgement after 5. Even a 422.1 ms miss leaves
-- room before grace. This example works for every possible budget start.
theorem example277 (started : Nat) (inside : started ≤ 100) :
    separated 0 100 12100 12200 50 ∧
    let due := started + budget
    let upper := 100 + budget
    let observed := upper + 4221
    observed + early < 12200 + grace ∧
    upper + tolerance < observed ∧
    compatible due due due observed ∧
    ∃ late, upper + tolerance < late ∧ compatible due late late observed ∧
      late + 1 = observed := by
  refine ⟨?_, ?_, ambiguous _ _ _ (by omega) (by omega)⟩
  · unfold separated age early budget tolerance grace
    omega
  · unfold budget early grace
    omega

-- An independently bounded completion time can distinguish the histories.
-- Include clock alignment error in [lo, hi]. A matching host report gives
-- an upper bound alone. A late report alone cannot certify late completion.
theorem distinguish (due upper completed lo hi observed : Nat)
    (bounds : lo ≤ completed ∧ completed ≤ hi)
    (offset : upper + 4220 ≤ observed) (bounded : due ≤ upper) :
    (hi ≤ due → completed ≤ due ∧ completed + 4220 ≤ observed) ∧
    (upper + tolerance < lo → upper + tolerance < completed) := by
  omega

-- capture.py observer control. A sample after both the report and EOF
-- within tolerance rules out blaming their arrival for the cutoff miss.
-- "returning" bounds the original sample from below, before any exception.
theorem observerControl (upper eof returning observed : Nat)
    (arrived : eof ≤ upper + tolerance) (held : upper + tolerance < returning)
    (ordered : returning ≤ observed) :
    upper + tolerance < observed ∧ 0 < returning - eof := by
  omega

-- Clock.cs server control. A late callback establishes a late read failure
-- only if that callback was necessary for this read to fail. Independent
-- elapsed-time checks or another cancellation source can break this premise.
theorem serverControl (upper callback completed report observed : Nat)
    (late : upper + tolerance < callback) (required : callback ≤ completed)
    (ordered : completed ≤ report ∧ report ≤ observed) :
    upper + tolerance < completed ∧ upper + tolerance < observed := by
  omega

-- An alternative lower bound comes from a proven cap on *all* delay
-- after completion. The strict comparison matters at the tolerance edge.
theorem boundedDelay (upper completed observed cap : Nat)
    (delay : completed ≤ observed ∧ observed ≤ completed + cap)
    (late : upper + tolerance + cap < observed) :
    upper + tolerance < completed := by
  omega

end ReaderClock
