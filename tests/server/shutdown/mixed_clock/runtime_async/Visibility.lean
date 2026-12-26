import Std

namespace Visibility

-- One reader interval, from the previous control line through the last
-- FIONREAD before control_line. The half, last-body-byte and socket EOF
-- markers belong to the data stream. These counts belong to the pipe.
structure Snapshot where
  before : Nat
  after : Nat
  pending : Nat

-- Assume the first unread byte becomes visible at arrival, possibly
-- before the first probe. No reads, read-ahead or competing consumers
-- during the interval. Under monotone pending counts, the empty/positive
-- projection is a single transition. Each ioctl observes one instant
-- inside its bracket. The strict bound assumes a common time scale and
-- no equal timestamp for an empty observation and a later arrival.
def agrees (arrival : Nat) (s : Snapshot) : Prop :=
  ∃ point, s.before ≤ point ∧ point ≤ s.after ∧
    (0 < s.pending ↔ arrival ≤ point)

-- For a single probe, these are the sharp constraints on that projection.
-- Neither a complete line nor the writer's completion time follows.
theorem single (arrival : Nat) (s : Snapshot) :
    agrees arrival s ↔ s.before ≤ s.after ∧
      (s.pending = 0 → s.before < arrival) ∧
      (0 < s.pending → arrival ≤ s.after) := by
  constructor
  · rintro ⟨point, lo, hi, seen⟩
    omega
  · intro valid
    refine ⟨if s.pending = 0 then s.before else s.after, ?_⟩
    split <;> omega

def lower (xs : List Snapshot) : Option Nat :=
  ((xs.filter (fun s => s.pending == 0)).map Snapshot.before).max?

def upper (xs : List Snapshot) : Option Nat :=
  ((xs.filter (fun s => 0 < s.pending)).map Snapshot.after).min?

theorem bounds (xs : List Snapshot) (arrival : Nat)
    (valid : ∀ s ∈ xs, agrees arrival s) :
    (∀ lo, lower xs = some lo → lo < arrival) ∧
    (∀ hi, upper xs = some hi → arrival ≤ hi) := by
  constructor
  · intro lo found
    have mem := List.max?_mem (fun (a b : Nat) => by omega) found
    obtain ⟨s, inside, rfl⟩ := List.mem_map.mp mem
    obtain ⟨member, empty⟩ := List.mem_filter.mp inside
    exact ((single arrival s).mp (valid s member)).2.1 (eq_of_beq empty)
  · intro hi found
    have mem := List.min?_mem (fun (a b : Nat) => by omega) found
    obtain ⟨s, inside, rfl⟩ := List.mem_map.mp mem
    obtain ⟨member, positive⟩ := List.mem_filter.mp inside
    exact ((single arrival s).mp (valid s member)).2.2 (of_decide_eq_true positive)

-- Missing endpoints impose no extra constraint. In particular an initially
-- positive pipe supplies no lower bound, and an all-empty prefix gives no
-- upper bound or assurance that a byte will ever arrive.
example : lower [⟨5, 6, 1⟩] = none ∧ upper [⟨5, 6, 0⟩] = none := by decide

-- EofHasReport in Visibility.tla fails even when the EOF probe has
-- returned. An empty result can also predate arrival within its own read.
example : agrees 120 ⟨101, 105, 0⟩ ∧ agrees 103 ⟨101, 105, 0⟩ := by
  simp [single]

-- EOF was observed at 100. Even with a byte pending at the probe just
-- after EOF, the same four observations allow arrival on either side.
private def trace : List Snapshot :=
  [⟨40, 41, 0⟩, ⟨90, 91, 0⟩, ⟨101, 102, 1⟩, ⟨110, 111, 10⟩]

example : lower trace = some 90 ∧ upper trace = some 102 ∧
    99 < 100 ∧ 100 < 101 ∧ ∀ s ∈ trace, agrees 99 s ∧ agrees 101 s := by
  simp [trace, single, lower, upper, Nat.max_def, Nat.min_def]

end Visibility
