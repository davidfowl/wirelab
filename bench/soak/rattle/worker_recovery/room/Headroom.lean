import Std

namespace Headroom

-- Assume all grants are still live at Cohort.wave's first /free handler.
-- Worker::serve holds each upload through collect_into. The probe needs
-- another worker from the same listener. Parked idle sockets are omitted.
def Assignment (workers slots : Nat) : Prop :=
  ∃ (probe : Nat) (uploads : List Nat), uploads.length = slots ∧
    (probe :: uploads).Nodup ∧ probe :: uploads ⊆ List.range workers

private theorem count (ids pool : List Nat) (unique : ids.Nodup) (sub : ids ⊆ pool) :
    ids.length ≤ pool.length := by
  induction ids generalizing pool with
  | nil => simp
  | cons x xs ih =>
    obtain ⟨fresh, nodup⟩ := List.nodup_cons.mp unique
    have hx : x ∈ pool := sub (by simp)
    have rest : xs ⊆ pool.erase x := by
      intro y hy
      have ne : y ≠ x := fun e => fresh (e ▸ hy)
      exact (List.mem_erase_of_ne ne).mpr (sub (List.mem_cons_of_mem x hy))
    have h := ih _ nodup rest
    rw [List.length_erase_of_mem hx] at h
    have pos := List.length_pos_of_mem hx
    rw [List.length_cons]
    omega

def required (slots : Nat) := slots + 1

-- The converse constructs a static assignment only. Other work, timeouts
-- and scheduling can still prevent the driver from making progress.
theorem capacity (workers slots : Nat) :
    Assignment workers slots ↔ required slots ≤ workers := by
  constructor
  · rintro ⟨probe, uploads, grants, unique, sub⟩
    simpa [required, grants] using count _ _ unique sub
  · intro room
    unfold required at room
    refine ⟨slots, List.range slots, List.length_range, ?_, ?_⟩
    · simp [List.nodup_range]
    · intro w hw
      simp only [List.mem_cons, List.mem_range] at hw ⊢
      omega

example : Assignment 8 7 := by rw [capacity]; decide
example : ¬Assignment 8 8 := by rw [capacity]; decide
example : Assignment 9 8 := by rw [capacity]; decide

end Headroom

def main (args : List String) : IO Unit := do
  let [some workers, some slots] := args.map String.toNat?
    | throw (IO.userError "expected WORKERS SLOTS")
  let n := Headroom.required slots
  IO.println s!"{n} {decide (n ≤ workers)}"
