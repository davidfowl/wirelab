import Std

namespace ReaderGrace

-- #278. Nanoseconds on one monotonic clock, for the same third reader.
-- The observer's upper estimate is receipt of "draining" plus 1800 ms.
-- staggered_result.fail rejects strictly after another 300 ms.
abbrev slack := 300000000
def cutoff (draining : Nat) := draining + 1800000000 + slack

-- Select only a chain of ordered observations. "propagation" must be on
-- the path to this continuation. Concurrent callbacks and pending I/O can
-- be incomparable. Report receipt precedes checking EOF in the observer,
-- which says nothing about the order of packet arrival and host printing.
structure Chain where
  timer : Nat
  propagation : Nat
  continuation : Nat
  report : Nat
  eof : Nat

def ordered (p : Chain) : Prop :=
  p.timer ≤ p.propagation ∧ p.propagation ≤ p.continuation ∧
  p.continuation ≤ p.report ∧ p.report ≤ p.eof

def crosses (limit a b : Nat) : Prop := a ≤ limit ∧ limit < b

-- The first sample above the cutoff locates an interval. This gives no
-- causal attribution or estimate of time spent executing on a CPU.
theorem firstCrossing (p : Chain) (limit : Nat) (order : ordered p) :
    limit < p.eof ↔
      limit < p.timer ∨ crosses limit p.timer p.propagation ∨
      crosses limit p.propagation p.continuation ∨
      crosses limit p.continuation p.report ∨ crosses limit p.report p.eof := by
  unfold ordered at order
  unfold crosses
  omega

-- Two disjoint intervals in the chain cannot both contain the crossing.
theorem uniqueCrossing (limit a b c d : Nat) (first : crosses limit a b)
    (orderedAfter : b ≤ c) : ¬ crosses limit c d := by
  unfold crosses at *
  omega

-- A new, ordered timestamp splits a crossing into exactly one of two
-- intervals. Equality at the cutoff still passes the portable check.
theorem refineCrossing (limit a b t : Nat) (crossing : crosses limit a b)
    (between : a ≤ t ∧ t ≤ b) :
    t - a + (b - t) = b - a ∧
    ((crosses limit a t ∧ ¬ crosses limit t b) ∨
     (crosses limit t b ∧ ¬ crosses limit a t)) := by
  unfold crosses at *
  omega

-- Exact offsets from the upper estimate in ../trials.jsonl, row 1.
-- Propagation was unobserved. Placing it on either side of the cutoff
-- fits the same callback, handler catch, report receipt and EOF.
def trial (t : Nat) : Chain := ⟨65856454, t, 438266841, 464508117, 483776988⟩

theorem missingPropagation :
    (∃ t, ordered (trial t) ∧ crosses slack (trial t).timer t) ∧
    (∃ t, ordered (trial t) ∧ crosses slack t (trial t).continuation) := by
  exact ⟨⟨310000000, by unfold ordered crosses trial slack; decide⟩,
         ⟨290000000, by unfold ordered crosses trial slack; decide⟩⟩

-- ../pilot.jsonl, row 1. The longest recorded gap was timer to catch
-- (151.3 ms). The first late sample was EOF, just 62.8 ms after report
-- receipt. The missing propagation point can be anywhere in the first gap.
def pilot (t : Nat) : Chain := ⟨36108048, t, 187386826, 258006952, 320792811⟩

theorem longestIsEarlier (t : Nat) (order : 36108048 ≤ t ∧ t ≤ 187386826) :
    let p := pilot t
    ordered p ∧ crosses slack p.report p.eof ∧ p.propagation ≤ slack ∧
    p.continuation - p.timer > p.report - p.continuation ∧
    p.continuation - p.timer > p.eof - p.report := by
  simp only [pilot, ordered, crosses, slack] at *
  omega

-- Vary only the delay between EOF and the portable sample. This assumes
-- the entire earlier trace is fixed. A probe may also change scheduling
-- before EOF, so comparing two builds does not establish this premise.
theorem fixedPrefix (p : Chain) (draining cost : Nat) :
    (∀ a b, b ≤ p.eof → crosses (cutoff draining) a b →
      cutoff draining < p.eof ∧ cutoff draining < p.eof + cost ∧
      ¬ crosses (cutoff draining) p.eof (p.eof + cost)) ∧
    (p.eof ≤ cutoff draining →
      (cutoff draining < p.eof + cost ↔ cutoff draining - p.eof < cost)) := by
  constructor
  · intro a b h crossed
    have later := uniqueCrossing _ _ _ _ (p.eof + cost) crossed h
    unfold crosses at crossed
    exact ⟨by omega, by omega, later⟩
  · omega

end ReaderGrace
