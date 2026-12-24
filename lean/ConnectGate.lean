import ConnectPolicy
import CloseClauses
import HandoffGate

namespace ConnectGate

theorem exact (t : Bool) (s : Nat) (c a : Bool) (r : Nat) :
    closeSpec t s c a r ↔ r = if ConnectPolicy.veto t s c a then 1 else 0 := by
  cases t <;> cases c <;> cases a <;> simp [closeSpec, ConnectPolicy.veto] <;>
    (try split) <;> omega

theorem agreement (impl : Bool → Nat → Bool → Bool → Nat)
    (verified : ∀ t s c a, closeSpec t s c a (impl t s c a))
    (t : Bool) (s : Nat) (c a : Bool) :
    (impl t s c a == 1) = ConnectPolicy.veto t s c a := by
  rw [(exact ..).mp (verified t s c a)]
  cases ConnectPolicy.veto t s c a <;> decide

-- The two Rattle proofs refer to separate functions. This theorem
-- describes the composition the client must call with the same intent.
variable (close : Bool → Nat → Bool → Bool → Nat)
    (grant : Bool → Nat → Bool → Bool → Nat → Bool → Nat)
    (vc : ∀ t s c a, closeSpec t s c a (close t s c a))
    (vg : ∀ t s c n k f, handoffSpec t s c n k f (grant t s c n k f))

include vc vg in
theorem composed : ConnectPolicy.Matches
    (fun t s c a n k f => grant t s (close t s c a == 1) n k f == 1) := by
  intro t s c a n k f
  change (grant t s (close t s c a == 1) n k f == 1) = true ↔ _
  rw [agreement close vc]
  exact ConnectPolicy.policy (HandoffGate.agreement grant vg) t s c a n k f

def ownerAgreement := ConnectPolicy.switchOwner (composed close grant vc vg)

-- A faithful model of the two control builds, conditional on the reader
-- implementing its early 1xx check. The second build lets just 101 through.
def changed (readerChecks101 : Bool) : ConnectPolicy.Decision := fun t s c a n k f =>
  if s < 200 && c && (readerChecks101 || s != 101) then false
  else grant t s (close t s (c && !(a && s == 101)) a == 1) n k f == 1

include vc vg in
theorem masked : ConnectPolicy.Matches (changed close grant true) := by
  intro t s c a n k f
  by_cases early : s < 200
  · cases c
    · simpa [changed] using composed close grant vc vg t s false a n k f
    · cases t <;> simp [changed, early, Nat.not_le.mpr early]
  · have other : s ≠ 101 := by omega
    have cmp : (s == 101) = false := by simp [other]
    simpa [changed, early, other, cmp] using composed close grant vc vg t s c a n k f

include vc vg in
theorem exposed : ¬ ConnectPolicy.Matches (changed close grant false) := by
  intro matchesAll
  have accepts := (composed close grant vc vg false 101 false true true 1 false).mpr (by simp)
  have rejects := matchesAll false 101 true true true 1 false
  simp [changed] at rejects
  exact rejects (by simpa using accepts)

#print axioms masked
#print axioms exposed
#print axioms composed
#print axioms ownerAgreement
#print axioms exact
#print axioms agreement
end ConnectGate
