import Std

namespace ParkedHead

-- An admitted, uncommitted request cut by EOF before the head finishes.
-- Assume one reader, non-consuming Fill, and no cancellation, other
-- error or earlier rejection. The compiled method boundaries, deadlines
-- and cleanup are outside this model.
inductive Action where
  | silentClose | badRequestClose
  deriving DecidableEq

-- Enough input for Fill means at least one byte, including buffered data.
-- EOF inside LineBytes becomes an incomplete head (400). A finished line
-- instead continues with the next reader.
def fill (bytes : Nat) (next : Action) : Action :=
  if bytes = 0 then .silentClose else next

def requestLine (first : Bool) (bytes : Nat) (complete : Bool) (next : Action) : Action :=
  let body := if complete then next else Action.badRequestClose
  if first then fill bytes body else body

inductive Arm where
  | stock | lift | split | skipRetry

-- Both moved versions prefetch in Session on entry. After an optional
-- CRLF, Lift prefetches in Session and Split in ProcessRequest.
def start (arm : Arm) (retry : Bool) (bytes : Nat) (complete : Bool) (next : Action) :=
  let line := requestLine false bytes complete next
  match arm with
  | .stock => requestLine true bytes complete next
  | .lift => fill bytes line
  | .split => if retry then fill bytes line else
      match bytes with
      | 0 => Action.silentClose  -- EOF propagates before ProcessRequest
      | _ + 1 => line
  | .skipRetry => if retry then line else fill bytes line

-- As in HeadEOF.exactAfter, count complete nonempty lines and the
-- unfinished line's bytes after the optional CRLF. Use only the minimum
-- two bytes per finished line, since Fill observes emptiness alone.
def outcome (arm : Arm) (ignored : Bool) (lines bytes : Nat) : Action :=
  let field := requestLine false bytes false .silentClose
  let head := start arm ignored (2 * lines + bytes) (lines != 0) field
  if ignored then start arm false 2 true head else head

-- HeadEOF imports extracted IL bytes. Restate its independent RHS here
-- so the three abstract callers can be checked without an assembly.
def spec (lines bytes : Nat) : Action :=
  if 2 * lines + bytes = 0 then .silentClose else .badRequestClose

theorem exactAfter (ignored : Bool) (lines bytes : Nat) :
    outcome .stock ignored lines bytes = spec lines bytes ∧
    outcome .lift ignored lines bytes = spec lines bytes ∧
    outcome .split ignored lines bytes = spec lines bytes := by
  cases ignored <;> cases lines <;> cases bytes <;> exact ⟨rfl, rfl, rfl⟩

-- The broken caller agrees everywhere except an EOF immediately after
-- the ignored CRLF. A lone CR still belongs to the first incomplete line.
theorem distinguishes (ignored : Bool) (lines bytes : Nat) :
    outcome .skipRetry ignored lines bytes ≠ spec lines bytes ↔
      ignored = true ∧ lines = 0 ∧ bytes = 0 := by
  cases ignored <;> cases lines <;> cases bytes <;>
    simp [outcome, start, requestLine, fill, spec, Nat.mul_succ]

example : outcome .skipRetry true 0 0 = .badRequestClose ∧
    outcome .split true 0 0 = .silentClose := by exact ⟨rfl, rfl⟩

end ParkedHead
