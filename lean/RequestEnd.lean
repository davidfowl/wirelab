import Std

namespace RequestEnd

-- Normal handler return, before response serialization. A request can be
-- followed by another only after consuming the entire encoded body.
abbrev Decision := Bool → Bool → Bool
def Exact (close : Decision) : Prop :=
  ∀ closing complete, close closing complete = false ↔ closing = false ∧ complete = true

def policy : Decision := fun closing complete => closing || !complete

theorem exact : Exact policy := by
  intro a b
  cases a <;> cases b <;> decide

-- A segmentation-independent statement of what the completion flag must mean.
-- The caller supplies the full *wire* image, including chunk framing and trailers.
def boundary (body : List UInt8) (segments : List (List UInt8)) : Bool :=
  decide (segments.flatten.length = body.length)

theorem split (body a b : List UInt8) (rest : List (List UInt8)) :
    boundary body ((a ++ b) :: rest) = boundary body (a :: b :: rest) := by
  simp [boundary, List.append_assoc]

theorem suffix {close : Decision} (h : Exact close) (closing : Bool)
    (body next unread : List UInt8) (segments : List (List UInt8))
    (stream : segments.flatten ++ unread = body ++ next)
    (reuse : close closing (boundary body segments) = false) :
    closing = false ∧ unread = next := by
  obtain ⟨hc, endAt⟩ := (h _ _).mp reuse
  have len : segments.flatten.length = body.length := of_decide_eq_true endAt
  have cut := congrArg (List.drop body.length) stream
  rw [← len, List.drop_left, len, List.drop_left] at cut
  exact ⟨hc, cut⟩

theorem unfinished {close : Decision} (h : Exact close)
    (seen missing : List UInt8) (segments : List (List UInt8))
    (consumed : segments.flatten = seen) (more : missing ≠ []) :
    close false (boundary (seen ++ missing) segments) = true := by
  have pos : 0 < missing.length := List.length_pos_iff.mpr more
  have ne : boundary (seen ++ missing) segments ≠ true := by
    simp [boundary, consumed, Nat.ne_of_gt pos]
  cases e : close false (boundary (seen ++ missing) segments) with
  | false => exact False.elim (ne ((h _ _).mp e).2)
  | true => rfl

-- A one-way safety contract admits a server that never reuses connections.
theorem incomplete :
    (∀ a b : Bool, (fun _ _ => true) a b = false → a = false ∧ b = true) ∧
    ¬ Exact (fun _ _ => true) := by
  constructor
  · simp
  · intro h
    have := (h false true).mpr ⟨rfl, rfl⟩
    contradiction

#print axioms exact
#print axioms split
#print axioms suffix
#print axioms unfinished
#print axioms incomplete
end RequestEnd
