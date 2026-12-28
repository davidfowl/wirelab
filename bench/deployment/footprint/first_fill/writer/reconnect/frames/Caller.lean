import IdleEOF

namespace IdleEOF.Caller

-- The Boolean crosses the await. The bytes represent the unread suffix
-- left in Wire, assumed stable until the caller resumes. Same scope as
-- IdleEOF, with no claim about compiled control flow or frame size.
def tryFill : Except Failure Bytes → Except Failure (Bool × Bytes)
  | .error e => .error e
  | .ok bs => .ok (!bs.isEmpty, bs)

def resume (first active : Bool) : Except Failure (Bool × Bytes) → Exit
  | .error e => .raised e
  | .ok (true, bs) => .arrived bs
  | .ok (false, _) =>
    if first then (if active then .raised .eof else .returned) else .raised .eof

-- Required Fill always throws on false. Only Session's first wait may
-- close normally. This compares exits even when no metric is recorded.
theorem exits (first active : Bool) (read : Except Failure Bytes) :
    resume first active (tryFill read) = fill .guarded first active read := by
  cases read with
  | error => rfl
  | ok bs =>
    cases bs with
    | cons => rfl
    | nil => cases first <;> cases active <;> rfl

theorem sameAsStock (first active stop expired : Bool) (suffix : Bytes)
    (refill : Except Failure Bytes) (next : Bool → Bytes → Observation) :
    observe active stop expired next (resume first active (tryFill (input suffix refill))) =
    observe active stop expired next (fill .stock first active (input suffix refill)) := by
  rw [exits]
  exact equivalent first active stop expired suffix refill next

-- Mistaking cancellation for false would swallow an idle caller's
-- cancellation even though both paths write nothing and count nothing.
example (next : Bool → Bytes → Observation) :
    observe false true true next (resume true false (tryFill (.error .ownCancellation))) ≠
    observe false true true next (resume true false (.ok (false, []))) := by
  intro h
  cases h

end IdleEOF.Caller
