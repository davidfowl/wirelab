import Std

namespace LiveResponses

-- One admitted, chunked response. All times use one monotonic Nat clock
-- starting at the write phase. Event gaps include waits and completed I/O.
-- Samples describe server writes. Client receipt and scheduler latency are
-- outside this model. A graceful stop can shorten the planned event list.
-- Stop is measured from that same origin. An absent final gap means there
-- was no successful last chunk (RFC 9112 §§7.1, 8), even if the host drained.
structure Budget where
  write : Nat
  stop : Option Nat := none
  grace : Nat := 0

-- Independent schedule rule. Grace can shorten the write window. The last
-- chunk must finish strictly before each applicable deadline.
def onTime (b : Budget) (t : Nat) : Prop :=
  t < b.write ∧ ∀ s, b.stop = some s → t < s + b.grace

def complete (b : Budget) (events : List Nat) (last : Option Nat) : Prop :=
  (∀ prior later, events = prior ++ later → onTime b prior.sum) ∧
  ∃ gap, last = some gap ∧ onTime b (events.sum + gap)

def cutoff (b : Budget) : Nat :=
  match b.stop with
  | none => b.write
  | some s => min b.write (s + b.grace)

-- Charge every event against the balance carried from the previous one.
def run : Nat → List Nat → Option Nat → Bool
  | _, [], none => false
  | left, [], some gap => decide (gap < left)
  | left, gap :: later, last =>
      if gap < left then run (left - gap) later last else false

theorem run_iff (left : Nat) (events : List Nat) (last : Option Nat) :
    run left events last = true ↔ ∃ gap, last = some gap ∧ events.sum + gap < left := by
  induction events generalizing left with
  | nil => cases last <;> simp [run]
  | cons d ds ih =>
    rw [run, List.sum_cons]
    split
    · rw [ih]
      exact exists_congr fun gap => and_congr_right fun _ => by omega
    · simp only [Bool.false_eq_true, false_iff, not_exists, not_and]
      intros
      omega

theorem cutoff_iff (b : Budget) (t : Nat) : t < cutoff b ↔ onTime b t := by
  cases b with
  | mk w stop g => cases stop <;> simp [cutoff, onTime, Nat.lt_min]

private theorem sum_append (xs ys : List Nat) : (xs ++ ys).sum = xs.sum + ys.sum := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp [ih, Nat.add_assoc]

-- One final timestamp suffices because every gap is nonnegative.
theorem accepts_iff (b : Budget) (events : List Nat) (last : Option Nat) :
    run (cutoff b) events last = true ↔ complete b events last := by
  rw [run_iff]
  constructor
  · rintro ⟨gap, rfl, lt⟩
    refine ⟨?_, gap, rfl, (cutoff_iff b _).mp lt⟩
    intro prior later eq
    rw [← cutoff_iff]
    rw [eq, sum_append] at lt
    omega
  · rintro ⟨_, gap, rfl, ok⟩
    exact ⟨gap, rfl, (cutoff_iff b _).mpr ok⟩

theorem noRenewal (b : Budget) (prior later : List Nat) (last : Option Nat)
    (expired : ¬ onTime b prior.sum) :
    run (cutoff b) (prior ++ later) last = false := by
  cases h : run (cutoff b) (prior ++ later) last with
  | false => rfl
  | true => exact (expired (((accepts_iff b _ _).mp h).1 prior later rfl)).elim

-- A faulty rolling budget tests every gap against a fresh full window.
def rolling (limit : Nat) (events : List Nat) (last : Nat) : Bool :=
  (events ++ [last]).all (fun gap => decide (gap < limit))

-- All three events fit. The final chunk on the boundary is too late.
example : run 30 [9, 10, 10] (some 0) = true ∧
          run 30 [9, 10, 10] none = false ∧
          run 30 [9, 10, 10] (some 1) = false ∧
          run 30 [9, 10, 10] (some 2) = false ∧
          rolling 30 [9, 10, 10] 2 = true := by decide

-- A longer opt-in permits a 31-tick completion, until stop at 28 and grace 3.
example : run (cutoff { write := 40 }) [10, 10, 10] (some 1) = true ∧
          run (cutoff { write := 40, stop := some 28, grace := 3 })
            [10, 10, 10] (some 1) = false := by decide

end LiveResponses
