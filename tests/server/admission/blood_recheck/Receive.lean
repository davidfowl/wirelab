import Std

namespace BloodRecheck

-- #191. Start after the first WouldBlock and successful should_give_up.
-- The worker owns the sole reader and rx is empty. A healthy nonblocking
-- recv_upto takes a positive FIFO prefix if bytes are queued. Its effective
-- width may be short. EOF and non-WouldBlock errors are separate observations.
abbrev Bytes := List UInt8

inductive Snapshot where
  | openPeer (queued : Bytes)
  | eof
  | error (code : Nat)

inductive Next where
  | request (deadline : Nat) (rx pending : Bytes)
  | expired
  | endOfStream
  | failed (code : Nat)

-- A positive width is encoded as extra + 1. Only WouldBlock gives none.
def arrived (deadline extra : Nat) : Snapshot → Option Next
  | .openPeer [] => none
  | .openPeer (b :: rest) =>
      some (.request deadline (b :: rest.take extra) (rest.drop extra))
  | .eof => some .endOfStream
  | .error code => some (.failed code)

def selected (recheck : Bool) (deadline extra : Nat) (snapshot : Snapshot) : Next :=
  if recheck then (arrived deadline extra snapshot).getD .expired else .expired

theorem outcomes (deadline extra code : Nat) :
    selected true deadline extra .eof = .endOfStream ∧
    selected true deadline extra (.error code) = .failed code ∧
    ∀ s, selected true deadline extra s = .expired ↔ s = .openPeer [] := by
  refine ⟨rfl, rfl, ?_⟩
  intro s
  cases s with
  | openPeer q => cases q <;> simp [selected, arrived]
  | _ => simp [selected, arrived]

-- Bytes arriving after the receive remain behind the unread suffix. This
-- is a conservation property, not a guarantee that parsing finishes in time.
theorem preserve (deadline extra : Nat) (queued later : Bytes) (h : queued ≠ []) :
    ∃ rx pending, selected true deadline extra (.openPeer queued) = .request deadline rx pending ∧
      rx ≠ [] ∧ rx ++ (pending ++ later) = queued ++ later := by
  cases queued with
  | nil => contradiction
  | cons b rest =>
    refine ⟨b :: rest.take extra, rest.drop extra, rfl, by simp, ?_⟩
    rw [← List.append_assoc, List.cons_append, List.take_append_drop]

def get : Bytes := "GET / HTTP/1.1\r\nHost: example.org\r\n\r\n".toUTF8.data.toList

-- All nonempty prefixes of the fixture, including the whole request.
theorem splitGet (deadline extra cut : Nat) (positive : 0 < cut) (bound : cut ≤ get.length) :
    ∃ rx pending,
      selected true deadline extra (.openPeer (get.take cut)) = .request deadline rx pending ∧
      rx ≠ [] ∧ rx ++ (pending ++ get.drop cut) = get := by
  have nonempty : get.take cut ≠ [] := by
    intro empty
    have len := congrArg List.length empty
    rw [List.length_take, Nat.min_eq_left bound, List.length_nil] at len
    omega
  simpa only [List.take_append_drop] using
    preserve deadline extra (get.take cut) (get.drop cut) nonempty

-- Same eventual bytes. The old path skips the receive even if all bytes
-- are present. A final empty receive can still precede a complete arrival.
theorem omission (deadline extra : Nat) :
    get.length = 37 ∧
    selected false deadline extra (.openPeer get) = .expired ∧
    selected true deadline extra (.openPeer get) ≠ .expired ∧
    ∃ cut, get.take cut ++ get.drop cut = get ∧ get.drop cut = get ∧
      selected true deadline extra (.openPeer (get.take cut)) = .expired := by
  refine ⟨by decide, rfl, ?_, 0, List.take_append_drop .., rfl, rfl⟩
  intro expired
  have empty := ((outcomes deadline extra 0).2.2 _).mp expired
  have nonempty : get ≠ [] := by decide
  exact nonempty (Snapshot.openPeer.inj empty)

#print axioms outcomes
#print axioms preserve
#print axioms splitGet
#print axioms omission
end BloodRecheck
