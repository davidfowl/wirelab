import Std

namespace DuplexResponse

-- #58. Start after the response head has been committed. Each read
-- event comes from the request decoder. A data event represents n+1
-- decoded bytes, independent of chunk and transport segmentation.
-- Chunk sizes, data delimiters and trailer lines are already validated.
-- The event mapping, scheduling, timers and transport are assumptions.
-- No link from these predicates to compiled code is claimed.
inductive Read where
  | data (n : Nat)
  | last
  | trailer
  | blank
  deriving DecidableEq

inductive Cursor where
  | fixed (left : Nat)
  | chunks
  | trailers
  | done
  | invalid
  deriving DecidableEq

-- RFC 9112 §§6.3 and 7.1. Describe whole input sequences independently
-- of the online decoder. Fixed lengths are built by addition. The chunked
-- grammar allows no payload after last and requires a final empty line.
inductive Framed : Cursor → List Read → Prop where
  | empty : Framed (.fixed 0) []
  | more : Framed (.fixed left) xs → Framed (.fixed (n + 1 + left)) (.data n :: xs)
  | data : Framed .chunks xs → Framed .chunks (.data n :: xs)
  | last : Framed .trailers xs → Framed .chunks (.last :: xs)
  | trailer : Framed .trailers xs → Framed .trailers (.trailer :: xs)
  | blank : Framed .trailers [.blank]
  | done : Framed .done []

def advance : Cursor → Read → Cursor
  | .fixed left, .data n => if n < left then .fixed (left - (n+1)) else .invalid
  | .chunks, .data _ => .chunks
  | .chunks, .last => .trailers
  | .trailers, .trailer => .trailers
  | .trailers, .blank => .done
  | _, _ => .invalid

def complete : Cursor → Bool
  | .fixed 0 | .done => true
  | _ => false

private theorem consume (c : Cursor) (r : Read) (xs : List Read) :
    Framed (advance c r) xs ↔ Framed c (r :: xs) := by
  constructor
  · cases c <;> cases r <;> simp only [advance] <;> intro h
    all_goals try exact Framed.data h
    all_goals try exact Framed.last h
    all_goals try exact Framed.trailer h
    all_goals try cases h
    · rename_i left n
      split at h
      · have add : n + 1 + (left - (n + 1)) = left := by omega
        exact add ▸ Framed.more h
      · cases h
    · exact Framed.blank
  · intro h
    cases h with
    | more h =>
      rename_i left n
      have fits : n < n + 1 + left := by omega
      have rest : n + 1 + left - (n + 1) = left := by omega
      simpa [advance, fits, rest] using h
    | data h | last h | trailer h => exact h
    | blank => exact Framed.done

private theorem empty (c : Cursor) : complete c = true ↔ Framed c [] := by
  constructor
  · cases c with
    | fixed n => cases n <;> simp [complete, Framed.empty]
    | done => exact fun _ => .done
    | _ => simp [complete]
  · intro h
    cases h <;> rfl

inductive Event where
  | read (part : Read)
  | sent (first : UInt8) (rest : List UInt8)
  | failed
  deriving DecidableEq

-- "joined" represents successful producer return AND retirement of both
-- sides without a fault or abandoned operation. A failed write or read can
-- also occur earlier in a trace, including when a callback catches it.
inductive Retirement where
  | joined
  | producerFailed
  | writerFailed
  | readerFailed
  deriving DecidableEq

abbrev Chunk := UInt8 × List UInt8

structure Output where
  chunks : List Chunk
  sendEnd : Bool
  deriving DecidableEq

-- sendEnd authorizes one attempt to send the staged terminal section.
-- Until then only nonempty response chunks can have completed.
def run (c : Cursor) (retired : Retirement) : List Event → Output
  | [] => ⟨[], complete c && retired == .joined⟩
  | .failed :: _ => ⟨[], false⟩
  | .read r :: es => run (advance c r) retired es
  | .sent b bs :: es =>
    let out := run c retired es
    { out with chunks := (b,bs) :: out.chunks }

def inputs (es : List Event) := es.filterMap fun
  | .read r => some r
  | _ => none

def writes (es : List Event) := es.filterMap fun
  | .sent b bs => some (b,bs)
  | _ => none

-- The local duplex contract is stronger than RFC 9112 §9.3's requirement
-- on reuse. The response must stay incomplete even on a closing connection
-- if the producer returns with input still outstanding.
theorem terminal (c : Cursor) (retired : Retirement) (es : List Event) :
    (run c retired es).sendEnd = true ↔
      Framed c (inputs es) ∧ retired = .joined ∧ .failed ∉ es := by
  induction es generalizing c with
  | nil => simp [run, empty, inputs]
  | cons e es ih =>
    cases e with
    | failed => simp [run]
    | read r => simp [run, ih, consume, inputs]
    | sent => simp [run, ih, inputs]

-- All schedules with the same per-direction order have the same successful
-- observation. In particular a write does not consume any request bytes.
theorem interleaving (c : Cursor) (es : List Event)
    (framed : Framed c (inputs es)) (ok : .failed ∉ es) :
    run c .joined es = ⟨writes es, true⟩ := by
  induction es generalizing c with
  | nil =>
    have ended := (empty c).mpr framed
    simp [run, writes, ended]
  | cons e es ih =>
    cases e with
    | failed => simp at ok
    | read r =>
      simp at ok
      exact ih _ ((consume c r _).mpr framed) ok
    | sent =>
      simp at ok
      simp [run, ih c framed ok, writes]

-- A fault preserves only the already completed chunks. Arbitrary later
-- events cannot restart output. A concurrent write admitted before
-- a read failed can finish after it. Serialize such a completed write
-- before the failure here. This is an assumption about the trace mapping,
-- not a claim about physical completion order. Partial bytes of a failed write
-- are outside this model, as is the caller's choice to omit a new status.
theorem stopped (c : Cursor) (retired : Retirement) (prior later : List Event)
    (ok : .failed ∉ prior) :
    run c retired (prior ++ .failed :: later) = ⟨writes prior, false⟩ := by
  induction prior generalizing c with
  | nil => rfl
  | cons e es ih =>
    cases e <;> simp at ok <;> simp [run, ih _ ok, writes]

-- RFC 9112 §§8, 9.3. The terminal write must itself succeed before reuse.
def reuse (out : Output) (sent closing : Bool) : Bool :=
  out.sendEnd && sent && !closing

theorem successor (c : Cursor) (retired : Retirement) (es : List Event)
    (sent closing : Bool) :
    reuse (run c retired es) sent closing = true ↔
      Framed c (inputs es) ∧ retired = .joined ∧ .failed ∉ es ∧
      sent = true ∧ closing = false := by
  simp [reuse, terminal, and_assoc]

-- Negative control. A policy which accepts the zero-size chunk as the
-- request end would send the response terminator with a trailer outstanding.
def acceptsLast (c : Cursor) := complete c || c == .trailers

theorem premature :
    let c := advance .chunks .last
    let es := [Event.sent 65 [], .read .last]
    acceptsLast c = true ∧ (run .chunks .joined es).sendEnd = false ∧
      (run .chunks .joined (es ++ [.read .trailer, .read .blank])).sendEnd = true := by
  decide

#print axioms terminal
#print axioms interleaving
#print axioms stopped
#print axioms successor
#print axioms premature

end DuplexResponse

namespace DuplexResponse.Admission

-- #58. The inspector resolves and removes four-byte metadata operands.
-- Branch displacements remain measured on the original byte stream.
-- Input is the failure reference sampled at the volatile load. Some false
-- represents a duplex reader without an error. None is an ordinary writer.
def sample (getter : List Nat) (failed : Bool) : Option Bool :=
  match getter with
  -- ldarg.0, volatile., ldfld failure, ldnull, cgt.un / ceq, ret
  | [2,254,19,123,20,254,3,42] => some failed
  | [2,254,19,123,20,254,1,42] => some (!failed)
  | _ => none

-- Permission here means reaching the ordinary length and busy checks.
-- The first branch skips pop, ldc.i4.0, br.s on a non-null reader.
-- The second skips the getter call on null. The third must jump over
-- ldstr, newobj IOException and throw exactly when the test is false.
def permits (getter block : List Nat) (reader : Option Bool) : Option Bool :=
  match block with
  | [2,123,37,45,4,38,22,43,5,40,branch,11,114,115,122] => do
    let flag ← match reader with
      | none => some false
      | some failure => sample getter failure
    match branch with
    | 44 => some (!flag)
    | 45 => some flag
    | _ => none
  | _ => none

def Exact (getter block : List Nat) : Prop :=
  permits getter block none = some true ∧
  permits getter block (some false) = some true ∧
  permits getter block (some true) = some false

-- The caller stores the same non-null input it passes to the delegate.
-- ldarg.0, ldarg input, stfld upload. Then test input and call the
-- duplex writer with input, this and token. All three loads must name one
-- argument. The inspector binds both uses of the writer upload field.
-- In the negative control ldnull replaces the load before stfld.
def installed (setup : List Nat) (failed : Bool) : Option (Option Bool) :=
  match setup with
  | [2,14,i,125,14,j,44,17,3,111,14,k,2,9,111] =>
    if i = j ∧ j = k then some (some failed) else none
  | [2,20,125,14,j,44,17,3,111,14,k,2,9,111] => if j = k then some none else none
  | _ => none

def Bound (setup : List Nat) : Prop :=
  installed setup false = some (some false) ∧ installed setup true = some (some true)

-- Conditional on reaching both blocks with a stable receiver and fields.
-- A failed read immediately before a new operation cannot admit that
-- operation, even if all of the caller's later events look successful.
theorem afterFailure (setup getter block : List Nat) (boundInput : Bound setup) (ok : Exact getter block)
    (c : Cursor) (prior later : List Event) (clean : .failed ∉ prior) :
    (installed setup true).bind (permits getter block) = some false ∧
    run c .joined (prior ++ .failed :: later) = ⟨writes prior, false⟩ :=
  ⟨by rw [boundInput.2]; exact ok.2.2, stopped c .joined prior later clean⟩

end DuplexResponse.Admission
