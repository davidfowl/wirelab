import Std

namespace Wire
-- Classify the response using the correlated request and status first.
-- A 101 or successful CONNECT hands off immediately after the head.
inductive Role where
  | request | response | noBody | handoff
  deriving DecidableEq, Repr
inductive Transfer where
  | absent | chunked | other | invalid
  deriving DecidableEq, Repr
inductive Length where
  | absent | valid | invalid
  deriving DecidableEq, Repr
inductive Mode where
  | empty | fixed | chunks | eof | switch | reject
  deriving DecidableEq, Repr

def responseRole (head connect : Bool) (code : Nat) : Role :=
  if code == 101 || (connect && 200 ≤ code && code < 300) then .handoff
  else if head || (100 ≤ code && code < 200) || code == 204 || code == 304 then .noBody
  else .response

-- RFC 9112 §6.3 priority, with the conservative reject option for TE + CL.
def decide (role : Role) (te : Transfer) (cl : Length) : Mode :=
  match role with
  | .noBody => .empty
  | .handoff => .switch
  | _ =>
    match te, cl with
    | .invalid, _ | _, .invalid => .reject
    | .absent, .valid => .fixed
    | .absent, .absent => if role == .request then .empty else .eof
    | .chunked, .absent => .chunks
    | .other, .absent => if role == .request then .reject else .eof
    | _, _ => .reject

theorem requestNeverEof (te : Transfer) (cl : Length) :
    decide .request te cl ≠ .eof := by cases te <;> cases cl <;> decide

theorem fixedIff (r : Role) (t : Transfer) (l : Length) :
    decide r t l = .fixed ↔
    (r = .request ∨ r = .response) ∧ t = .absent ∧ l = .valid := by
  cases r <;> cases t <;> cases l <;> decide

theorem conflict (r : Role) (t : Transfer) (l : Length)
    (hr : r = .request ∨ r = .response) (ht : t ≠ .absent) (hl : l ≠ .absent) :
    decide r t l = .reject := by
  rcases hr with rfl | rfl <;> cases t <;> cases l <;> first | contradiction | rfl

theorem headResponse (code : Nat) (h : code ≠ 101) (t : Transfer) (l : Length) :
    decide (responseRole true false code) t l = .empty := by
  simp [responseRole, h, decide]

theorem tunnel (code : Nat) (lo : 200 ≤ code) (hi : code < 300) (t : Transfer) (l : Length) :
    decide (responseRole false true code) t l = .switch := by
  simp [responseRole, lo, hi, decide]

def reusable (m : Mode) (complete closing : Bool) :=
  complete && !closing && (m == .empty || m == .fixed || m == .chunks)

theorem reuseSafe (m : Mode) (complete closing : Bool)
    (h : reusable m complete closing = true) :
    complete = true ∧ closing = false ∧ m ≠ .eof ∧ m ≠ .switch ∧ m ≠ .reject := by
  cases m <;> cases complete <;> cases closing <;> first | contradiction | decide

def modeName : Mode → String
  | .empty => "Empty" | .fixed => "Fixed" | .chunks => "Chunks"
  | .eof => "Eof" | .switch => "Switch" | .reject => "Reject"
end Wire

open Wire in
def main : IO Unit := do
  for r in [Role.request, .response, .noBody, .handoff] do
    for te in [Transfer.absent, .chunked, .other, .invalid] do
      for cl in [Length.absent, .valid, .invalid] do
        IO.println (modeName (Wire.decide r te cl))
