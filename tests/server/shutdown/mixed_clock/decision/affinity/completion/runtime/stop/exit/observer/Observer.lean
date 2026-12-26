import Std

namespace Observer

-- Ordered observations on one monotonic nanosecond clock. The deadline is
-- the portable stop limit. Callback is entry to the grace timer observer,
-- entered is the paused connection's forwarding callback entry, listener
-- follows its await, joined follows writer reports, and writing precedes
-- the stop line. The pair brackets writers 2 and 3, including any gap.
abbrev Ordered (mode callback first last entered listener joined writing : Nat) :=
  entered ≤ listener ∧ listener ≤ joined ∧
  ((mode = 0 ∧ callback ≤ first ∧ first ≤ last ∧ last ≤ entered ∧ joined ≤ writing) ∨
   (mode = 1 ∧ callback ≤ entered ∧ joined ≤ first ∧ first ≤ last ∧ last ≤ writing))

def pairSpan (first last : Nat) := last - first
def remainder (callback first last writing : Nat) := (first - callback) + (writing - last)
def crossed (deadline first last : Nat) : Nat :=
  if first ≤ deadline ∧ deadline < last then 1 else 0

-- Moving the sample pair changes which operations lie in the remainder.
-- Both terms are elapsed time, including scheduling, with no CPU attribution.
theorem partition (mode callback first last entered listener joined writing : Nat)
    (h : Ordered mode callback first last entered listener joined writing) :
    callback ≤ first ∧ first ≤ last ∧ last ≤ writing ∧
    pairSpan first last + remainder callback first last writing = writing - callback := by
  unfold Ordered at h
  unfold pairSpan remainder
  omega

theorem crossing (deadline first last : Nat) :
    crossed deadline first last = 1 ↔ first ≤ deadline ∧ deadline < last := by
  unfold crossed
  split <;> omega

-- A cut inside writer 2 suffices. The converse need not hold since the
-- deadline can also fall between the two samples or inside writer 3.
theorem duringWriterTwo (deadline first secondEnd last : Nat)
    (started : first ≤ deadline) (late : deadline < secondEnd) (ordered : secondEnd ≤ last) :
    crossed deadline first last = 1 :=
  (crossing _ _ _).mpr ⟨started, Nat.lt_of_lt_of_le late ordered⟩

theorem inlineSample (deadline callback first last entered listener joined writing : Nat)
    (h : Ordered 0 callback first last entered listener joined writing)
    (cut : crossed deadline first last = 1) :
    deadline < entered ∧ deadline < listener ∧ deadline < writing := by
  unfold Ordered at h
  rw [crossing] at cut
  omega

theorem joinedSample (deadline callback first last entered listener joined writing : Nat)
    (h : Ordered 1 callback first last entered listener joined writing)
    (cut : crossed deadline first last = 1) :
    entered ≤ deadline ∧ listener ≤ deadline ∧ joined ≤ deadline ∧ deadline < writing := by
  unfold Ordered at h
  rw [crossing] at cut
  omega

end Observer

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [mode, deadline, callback, first, last, entered, listener, joined, writing] :=
      (arg.splitOn ",").mapM String.toNat?
      | do
        IO.println "invalid"
        continue
    if Observer.Ordered mode callback first last entered listener joined writing then
      let span := Observer.pairSpan first last
      let rest := Observer.remainder callback first last writing
      IO.println s!"{span} {rest} {Observer.crossed deadline first last}"
    else
      IO.println "invalid"
