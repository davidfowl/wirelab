import Std

namespace Floating

-- At the first local pop only. "ready" includes that first guest.
-- No guest enters the hint queue. A full channel can refuse an offer.
def hints (ready : Nat) : Nat :=
  if ready < 8 then 0 else if ready >= 32 then 4 else ready / 8

def offers (ready : Nat) (quick first published : Bool) : Nat :=
  if quick && first && published then hints ready else 0

theorem once (ready : Nat) (quick published : Bool) :
    offers ready quick false published = 0 := by
  simp [offers]

theorem bounded (ready : Nat) :
    hints ready ≤ 4 ∧ 8 * hints ready ≤ ready ∧
    (hints ready > 0 ↔ ready ≥ 8) := by
  unfold hints
  repeat' first | omega | split

theorem attempts (ready accepted : Nat) (quick first published : Bool)
    (sent : accepted ≤ offers ready quick first published) :
    accepted * 8 ≤ 32 ∧
    (accepted > 0 → ready - 1 ≥ 7 ∧ first = true ∧ published = true ∧ quick = true) := by
  have h := bounded ready
  unfold offers at sent
  simp only [Bool.and_eq_true] at sent
  split at sent
  · rename_i active
    obtain ⟨⟨q, f⟩, p⟩ := active
    simp [q, f, p]
    omega
  · omega

-- Linearize each successful or failed try_send separately. A helper
-- can consume an earlier hint before the donor finishes sending.
theorem channel (depth : Nat) (cap : depth ≤ 4) :
    (if depth < 4 then depth + 1 else depth) ≤ 4 := by
  split <;> omega

-- Four donors each keep their own watch. Even when all helpers
-- choose one room there are still only eight executing workers.
theorem workers (a b c d : Nat) (helpers : a + b + c + d ≤ 4) :
    (1 + a) + (1 + b) + (1 + c) + (1 + d) ≤ 8 ∧ 1 + a ≤ 5 := by
  omega

-- One stable ready stack, newest pop first. A false observation
-- includes a failed hint. A true observation is a serialized pop by
-- either a helper or the owner. No inserts or job identity reuse.
def extract : List Bool → List Nat → List Nat × List Nat
  | [], jobs => ([], jobs)
  | false :: rest, jobs => extract rest jobs
  | true :: _, [] => ([], [])
  | true :: rest, j :: jobs =>
    let (out, left) := extract rest jobs
    (j :: out, left)

theorem conserved (polls : List Bool) (jobs : List Nat) :
    (extract polls jobs).1 ++ (extract polls jobs).2 = jobs := by
  induction polls generalizing jobs with
  | nil => simp [extract]
  | cons b bs ih =>
    cases b with
    | false => exact ih jobs
    | true =>
      cases jobs with
      | nil => rfl
      | cons j rest => simp [extract, ih]

theorem unique (polls : List Bool) (jobs : List Nat) (distinct : jobs.Nodup) :
    (extract polls jobs).1.Nodup ∧
    (∀ j ∈ (extract polls jobs).1, j ∉ (extract polls jobs).2) := by
  have all : ((extract polls jobs).1 ++ (extract polls jobs).2).Nodup := by
    rw [conserved]
    exact distinct
  unfold List.Nodup at all
  rw [List.pairwise_append] at all
  exact ⟨all.1, fun j hj hk => all.2.2 j hj j hk rfl⟩

end Floating
