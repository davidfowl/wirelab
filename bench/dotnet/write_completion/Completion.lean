import Std

namespace Completion

-- Decision model only. Assume a lawful awaiter, eventual completion,
-- and the context restoration rule of builder.Start. A Boolean check
-- failure stands for cancellation or expiration. Natural numbers name
-- transport exceptions and ambient values, preserving their identity.
inductive Write where
  | throws (error : Nat)
  | returned (pending : Bool) (failure : Option Nat)

inductive Result where
  | stopped | ok | transport (error : Nat)
  deriving DecidableEq

inductive Event where
  | check | write | suspend | consume | post
  deriving DecidableEq

structure Observation where
  events : List Event
  result : Result
  ambient : Nat
  deriving DecidableEq

open Event

-- The contract lists externally relevant steps in order. Consumption
-- means GetResult, including for an already successful IValueTaskSource.
def spec (initial : Nat) (blocked late : Bool) (w : Write) : Observation :=
  if blocked then ⟨[check], .stopped, initial⟩ else
  match w with
  | .throws e => ⟨[check, write], .transport e, initial⟩
  | .returned pending failure =>
    let calls := if pending then [check, write, suspend, consume] else [check, write, consume]
    match failure with
    | some e => ⟨calls, .transport e, initial⟩
    | none => ⟨calls ++ [post], if late then .stopped else .ok, initial⟩

def start (initial : Nat) (inside : Observation) : Observation :=
  {inside with ambient := initial}

-- Both the stock await and the candidate's slow path call GetResult
-- upon completion. An exception exits before the trailing check.
def finish (changed : Nat) (late pending : Bool) (failure : Option Nat) : Observation :=
  let steps := [check, write] ++ (if pending then [suspend] else []) ++ [consume]
  match failure with
  | some e => ⟨steps, .transport e, changed⟩
  | none => ⟨steps ++ [post], if late then .stopped else .ok, changed⟩

def stock (initial changed : Nat) (blocked late : Bool) (w : Write) : Observation :=
  start initial <| if blocked then ⟨[check], .stopped, initial⟩ else
    match w with
    | .throws e => ⟨[check, write], .transport e, changed⟩
    | .returned p e => finish changed late p e

def candidate (initial changed : Nat) (blocked late : Bool) (w : Write)
    (skip : Bool := false) : Observation :=
  start initial <| if blocked then ⟨[check], .stopped, initial⟩ else
    match w with
    | .throws e => ⟨[check, write], .transport e, changed⟩
    | .returned false none =>
      let fast := if skip then [] else [consume]
      ⟨[check, write] ++ fast ++ [post], if late then .stopped else .ok, changed⟩
    | .returned p e => finish changed late p e

theorem checked (initial changed : Nat) (blocked late : Bool) (w : Write) :
    stock initial changed blocked late w = spec initial blocked late w ∧
    candidate initial changed blocked late w = spec initial blocked late w := by
  cases blocked
  · cases w with
    | throws => exact ⟨rfl, rfl⟩
    | returned p e => cases p <;> cases e <;> exact ⟨rfl, rfl⟩
  · exact ⟨rfl, rfl⟩

theorem once (initial : Nat) (late p : Bool) (e : Option Nat) :
    (spec initial false late (.returned p e)).events.count consume = 1 := by
  cases p <;> cases e <;> rfl

theorem faultWins (initial e : Nat) (p : Bool) :
    (spec initial false true (.returned p (some e))).result = .transport e := by
  rfl

-- The fast-path omission is invisible even when the postcheck fails.
theorem missedLease (initial changed : Nat) (late : Bool) :
    let w := Write.returned false none
    let bad := candidate initial changed false late w true
    bad.result = (spec initial false late w).result ∧
    bad.events.count consume = 0 ∧ bad ≠ spec initial false late w := by
  refine ⟨rfl, rfl, ?_⟩
  intro same
  have impossible := congrArg Observation.events same
  exact (by decide : [check, write, post] ≠ [check, write, consume, post]) impossible

#print axioms checked
#print axioms once
#print axioms faultWins
#print axioms missedLease

-- An awaiter can throw the same exception from a canceled operation and
-- a faulted one. The caller can also inspect status before GetResult.
inductive Status where
  | success | canceled | faulted
  deriving DecidableEq

-- The direct test supplies the exception identity and whether it is
-- an OperationCanceledException. The model does not inspect CLR types.
def expected (isCancel : Nat → Bool) : Result → Status
  | .ok => .success
  | .stopped => .canceled
  | .transport e => if isCancel e then .canceled else .faulted

-- Completion and sampling are ordered instants. A pending snapshot
-- records no status, even if consumption later returns a known result.
def observe (sample done : Nat) (result : Result) (status : Status) :
    Result × Option Status :=
  (result, if done ≤ sample then some status else none)

theorem statusVisible (sample done : Nat) (r : Result) (a b : Status) :
    observe sample done r a ≠ observe sample done r b ↔ done ≤ sample ∧ a ≠ b := by
  by_cases h : done ≤ sample <;> simp [observe, h]

-- The signal fires on or after completion. Only the test can release
-- the lease, so status is still observable at the sample, before consumption.
theorem signaled (done signal sample : Nat) (ready : done ≤ signal)
    (waited : signal ≤ sample) (isCancel : Nat → Bool) (r : Result) (actual : Status) :
    observe sample done r actual = (r, some (expected isCancel r)) ↔
      actual = expected isCancel r := by
  simp [observe, Nat.le_trans ready waited]

theorem missedCancellation (sample done : Nat) (pending : sample < done) :
    observe sample done .stopped .faulted = observe sample done .stopped .canceled ∧
    observe done done .stopped .faulted ≠ observe done done .stopped .canceled := by
  simp [observe, Nat.not_le_of_gt pending]

#print axioms statusVisible
#print axioms signaled
#print axioms missedCancellation
end Completion
