import Std

namespace WatchedRead

-- On the successful path a single reader has
-- completed a successful, non-consuming empty receive and has the lease
-- back. Model SocketWatch.cs ReadSide.Try and the next Read decision.
-- Assume a fresh token check and a positive window. The socket may now
-- return any legal short count, EOF or WouldBlock. No scheduler, socket
-- errors, cancellation races or compiled code are verified.
inductive Result where
  | waitEvent
  | cancelled
  | complete (count : Nat) (more : Bool)
  deriving DecidableEq

-- none means WouldBlock. Only success can carry the full-window hint.
def attempt (size : Nat) : Option (Fin (size + 1)) → Result
  | none => .waitEvent
  | some count => .complete count.val (count.val == size)

def read (reported more ended cancelled : Bool) (size : Nat)
    (reply : Option (Fin (size + 1))) : Result :=
  if cancelled then .cancelled
  else if reported || more || ended then attempt size reply
  else .waitEvent

-- Even if the empty operation used the only report, an uncancelled
-- positive-size Read tries the socket. A new edge is unnecessary.
theorem retry (hint : Bool) (ready : attempt 0 (some 0) = .complete 0 hint)
    (reported ended cancelled : Bool) (n : Nat) (reply : Option (Fin (n + 2))) :
    read reported hint ended cancelled (n + 1) reply =
      if cancelled then .cancelled else attempt (n + 1) reply := by
  have h : hint = true := by simpa [attempt, eq_comm] using ready
  simp [read, h]

-- Unlike the readiness operation, zero on the positive window is EOF.
theorem eof (n : Nat) (reply : Option (Fin (n + 2))) :
    attempt (n + 1) reply = .complete 0 false ↔ reply = some 0 := by
  cases reply with
  | none => simp [attempt]
  | some count => simp [attempt, Fin.ext_iff] <;> omega

-- Controlled change: set more only for a *positive* full count.
-- With a consumed report and one available byte this would wait again.
example :
    let broken := (0 > 0 && (0 : Nat) == 0)
    read false broken false false 1 (some 1) = .waitEvent ∧
    read false true false false 1 (some 1) = .complete 1 true := by decide

end WatchedRead

namespace IdleFill

-- One eligible listener Fill. Assume successful pool operations, one
-- reader, no active split line, and no concurrent disposal. The caller
-- must have awaited the last write. The checker rejects an early release.
structure Leases where
  input : Bool
  split : Bool
  output : Bool

def empty : Leases := ⟨false, false, false⟩

inductive Step where
  | release | rent | normal | rescue
  deriving DecidableEq

-- normal uses the linked token. rescue uses the original head deadline.
-- Every attempted positive-size read needs a lease, even if cancelled.
def check (suffix : List UInt8) (writeDone : Bool) : Leases → List Step → Option Leases
  | s, [] => some s
  | _, .release :: rest =>
    if suffix.isEmpty && writeDone then check suffix writeDone empty rest else none
  | s, .rent :: rest =>
    if s.input then none else check suffix writeDone { s with input := true } rest
  | s, _ :: rest =>
    if s.input && suffix.isEmpty then check suffix writeDone s rest else none

-- rescue means the retirement catch ran AND DataAvailable was true.
-- Cancellation can precede the first ReadWindow or follow its evaluation.
inductive Path where
  | success
  | waitCancelled (rescue : Bool)
  | readCancelled (rescue : Bool)

def reads : Path → List Step
  | .success => [.normal]
  | .waitCancelled retry => if retry then [.rescue] else []
  | .readCancelled retry => if retry then [.normal, .rescue] else [.normal]

def plan (s : Leases) (suffix : List UInt8) (suspended : Bool) (path : Path) : List Step :=
  if !suffix.isEmpty then [] else
  let release := if suspended then [Step.release] else []
  let rent := if !(reads path).isEmpty && (suspended || !s.input) then [Step.rent] else []
  release ++ rent ++ reads path

theorem buffered (s : Leases) (b : UInt8) (bs : List UInt8) (wait : Bool) (path : Path) :
    plan s (b :: bs) wait path = [] := by rfl

theorem valid (s : Leases) (wait : Bool) (path : Path) :
    let kept := if wait then empty else s
    check [] true s (plan s [] wait path) =
      some { kept with input := kept.input || !(reads path).isEmpty } := by
  obtain ⟨input, split, output⟩ := s
  cases path <;> cases wait <;> cases input <;> try rfl
  all_goals rename_i retry
  all_goals cases retry <;> rfl

-- A cancelled suspended wait needs no rent unless rescue is attempted.
theorem cancel (s : Leases) :
    plan s [] true (.waitCancelled false) = [.release] ∧
    plan s [] true (.waitCancelled true) = [.release, .rent, .rescue] := by
  exact ⟨rfl, rfl⟩

-- Controls: bypass ReadWindow on rescue, or return a pending write's storage.
example : check [] true empty [.release, .rescue] = none ∧
    check [] false ⟨true, false, true⟩ [.release] = none := by
  exact ⟨rfl, rfl⟩

end IdleFill
