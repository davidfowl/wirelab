import Policy
namespace Cycle

-- A server may refuse a request for a missing length at the application
-- layer. The framer must still assign the empty boundary.
theorem noLength : Wire.decide .request .absent .absent = .empty := rfl

theorem unframeableRequest (l : Wire.Length) :
    Wire.decide .request .other l = .reject := by cases l <;> rfl

-- For ordinary responses the presence of framing metadata cannot cause
-- the sender to emit any body octets, even a zero chunk, for 204 or 304.
def send (status : Nat) (te : Wire.Transfer) (cl : Wire.Length) (encoded : List UInt8) :=
  match Wire.decide (Wire.responseRole false false status) te cl with
  | .empty | .reject | .switch => []
  | _ => encoded

theorem noBodyOctets (te : Wire.Transfer) (cl : Wire.Length) (body : List UInt8)
    (code : Nat) (h : code = 204 ∨ code = 304) :
    send code te cl body = [] := by rcases h with rfl | rfl <;> rfl

inductive Progress where
  | pending | done | failed
  deriving DecidableEq

inductive Switch where
  | ordinary | refused | accepted
  deriving DecidableEq

structure Exchange where
  request : Progress
  response : Progress
  keep : Bool
  peerClosed : Bool
  switch : Switch

def next (e : Exchange) (remaining : Nat) :=
  match e.request, e.response, e.switch with
  | .done, .done, .ordinary | .done, .done, .refused =>
    e.keep && !e.peerClosed && remaining > 1
  | _, _, _ => false

theorem nextIff (e : Exchange) (remaining : Nat) :
    next e remaining = true ↔
      e.request = .done ∧ e.response = .done ∧ e.switch ≠ .accepted ∧
      e.keep = true ∧ e.peerClosed = false ∧ 1 < remaining := by
  obtain ⟨req,res,k,closed,s⟩ := e
  cases req <;> cases res <;> cases s <;> simp [next,and_assoc]

theorem discardEof (e : Exchange) (left : Nat) (eof : e.peerClosed = true) :
    next e left = false := by
  cases h : next e left with
  | false => rfl
  | true => have := (nextIff e left).mp h; simp [eof] at this

-- Count only requests admitted to the application. Local policy determines
-- whether an already pipelined excess request gets 503 or a closed socket.
def admit (remaining offered : Nat) : Nat :=
  match remaining, offered with
  | 0, _ | _, 0 => 0
  | n+1, k+1 => 1 + admit n k

theorem exactLimit (remaining offered : Nat) :
    admit remaining offered = min remaining offered := by
  induction remaining generalizing offered with
  | zero => simp [admit]
  | succ n ih =>
    cases offered with
    | zero => simp [admit]
    | succ k => rw [admit, ih]; omega

-- Give every offered request an arbitrary identity. A finite budget
-- bounds dispatch independently of the number of reads that supplied it.
def dispatch {α : Type} : Nat → List α → List α
  | 0, _ => []
  | _, [] => []
  | k+1, x :: xs => x :: dispatch k xs

theorem orderedPrefix {α : Type} (left : Nat) (xs : List α) :
    dispatch left xs = xs.take left := by
  induction left generalizing xs with
  | zero => simp [dispatch]
  | succ k ih => cases xs <;> simp [dispatch,ih]

theorem dispatchCount {α : Type} (left : Nat) (xs : List α) :
    (dispatch left xs).length = admit left xs.length := by
  rw [orderedPrefix,List.length_take,exactLimit]

theorem dispatchSplit {α : Type} (left : Nat) (xs ys : List α) :
    dispatch left (xs ++ ys) =
      dispatch left xs ++ dispatch (left - (dispatch left xs).length) ys := by
  induction left generalizing xs with
  | zero => simp [dispatch]
  | succ k ih =>
    cases xs with
    | nil => simp [dispatch]
    | cons x xs => simp [dispatch,ih,Nat.succ_sub_succ_eq_sub]

end Cycle
#print axioms Cycle.orderedPrefix
#print axioms Cycle.dispatchSplit
#print axioms Cycle.nextIff
#print axioms Cycle.noBodyOctets
#print axioms Cycle.exactLimit
