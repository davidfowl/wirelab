import Std

namespace IdleInput.Cleanup

-- One owner, distinct leases, no active I/O or intervening acquisitions.
-- Returns succeed. The replacement rent may fail without issuing a lease.
-- This models ownership transitions, not the compiled C# or pool internals.
inductive Buffer where
  | input | split | response
  deriving DecidableEq

abbrev Owned := Buffer → Bool
abbrev Trace := Owned × List Buffer

def release (b : Buffer) (s : Trace) : Trace :=
  if s.1 b then (fun k => if k = b then false else s.1 k, s.2 ++ [b])
  else s

def dispose (s : Trace) : Trace :=
  release .response (release .split (release .input s))

theorem once (own : Owned) (b : Buffer) :
    (dispose (own, [])).1 b = false ∧
    (dispose (own, [])).2.count b = (own b).toNat := by
  cases b <;> cases hi : own .input <;> cases hs : own .split <;>
    cases hr : own .response <;> simp [dispose, release, hi, hs, hr]

def more : Nat → Trace → Trace
  | 0, s => s
  | n+1, s => dispose (more n s)

theorem repeated (s : Trace) (n : Nat) :
    more n (dispose s) = dispose s := by
  have twice : dispose (dispose s) = dispose s := by
    cases hi : s.1 .input <;> cases hs : s.1 .split <;> cases hr : s.1 .response <;>
      simp [dispose, release, hi, hs, hr]
  induction n with
  | zero => rfl
  | succ n ih => rw [more, ih, twice]

-- The input was returned for an idle wait. A failed rent leaves the
-- other two leases untouched. Count the earlier return as well.
theorem failedRent (own : Owned) (b : Buffer) :
    let after := release .input (own, [])
    (dispose after).1 b = false ∧ (dispose after).2.count b = (own b).toNat := by
  have same : dispose (release .input (own, [])) = dispose (own, []) := by
    cases hi : own .input <;> simp [dispose, release, hi]
  simpa only [same] using once own b

def earlyReturn (s : Trace) : Trace :=
  if s.1 .input then dispose s else s

example :
    let after := release .input (fun _ => true, [])
    (earlyReturn after).1 .split = true ∧ (earlyReturn after).1 .response = true ∧
    (earlyReturn after).2 = [.input] := by
  exact ⟨rfl, rfl, rfl⟩

end IdleInput.Cleanup
