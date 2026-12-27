import Std

namespace HintLoop

-- Decision model of the Rattle 103 loop. A grant means an earlier 100
-- for a framed upload. The validated cap is positive. Each list element
-- describes the next offered hint and the observations at its callback.
-- A failed write or flush includes late completion. No byte-delivery,
-- clock, compiler or eventual callback-completion claim is made here.
structure Hint where
  metadata : Bool := true
  writeOK : Bool := true
  flushOK : Bool := true
  canceled : Bool := false
  expired : Bool := false

inductive Event where
  | write | flush | callback | refuse | failed | canceled | timeout
  | continueFinal | checkSwitch
  deriving DecidableEq

abbrev Trace := List Event

-- The spec counts spent slots upwards. A refusal requests a closing 500;
-- checkSwitch hands off to ordinary switch validation, not acceptance.
def specStep (legacy : Bool) (h : Hint) (rest : Trace) : Trace :=
  let after := if h.canceled then [.canceled] else if h.expired then [.timeout] else rest
  let next := Event.callback :: after
  if legacy then next
  else if !h.metadata then [.refuse]
  else if !h.writeOK then [.write, .failed]
  else if !h.flushOK then [.write, .flush, .failed]
  else [.write, .flush] ++ next

def spent (cap used : Nat) (legacy tunnel switch : Bool) : List Hint → Trace
  | [] => if switch then [.refuse] else [.continueFinal]
  | h :: tail =>
    if tunnel ∨ cap ≤ used then [.refuse]
    else specStep legacy h (spent cap (used + 1) legacy tunnel switch tail)

def spec (cap : Nat) (grant legacy tunnel switch : Bool) (hs : List Hint) : Trace :=
  if hs.isEmpty then (if switch then [.checkSwitch] else [.continueFinal])
  else spent cap (if grant then 1 else 0) legacy tunnel switch hs

structure Rules where
  chargeGrant : Bool
  spend : Bool
  suppress : Bool
  flush : Bool
  cancel : Bool
  expiry : Bool

def correct : Rules := ⟨true, true, true, true, true, true⟩

-- Project the source branches, including the short circuit in and_then.
def projectStep (rules : Rules) (legacy : Bool) (h : Hint) (rest : Trace) : Trace :=
  let next := Event.callback ::
    (if rules.cancel && h.canceled then [.canceled]
     else if rules.expiry && h.expired then [.timeout] else rest)
  if legacy && rules.suppress then next
  else if h.metadata then
    Event.write :: (if h.writeOK then
      if rules.flush then Event.flush :: (if h.flushOK then next else [.failed])
      else next
    else [.failed])
  else [.refuse]

def remaining (rules : Rules) (left : Nat) (legacy tunnel switch : Bool) : List Hint → Trace
  | [] => if switch then [.refuse] else [.continueFinal]
  | h :: tail =>
    if tunnel || left == 0 then [.refuse]
    else
      let n := if rules.spend then left - 1 else left
      projectStep rules legacy h (remaining rules n legacy tunnel switch tail)

def project (rules : Rules) (cap : Nat) (grant legacy tunnel switch : Bool)
    (hs : List Hint) : Trace :=
  match hs with
  | [] => if switch then [.checkSwitch] else [.continueFinal]
  | _ :: _ =>
    let left := cap - (if rules.chargeGrant && grant then 1 else 0)
    remaining rules left legacy tunnel switch hs

private theorem step (legacy : Bool) (h : Hint) (rest : Trace) :
    projectStep correct legacy h rest = specStep legacy h rest := by
  cases h with
  | mk m w f c e =>
    cases legacy <;> cases m <;> cases w <;> cases f <;> rfl

theorem balance (cap used : Nat) (legacy tunnel switch : Bool) (hs : List Hint) :
    remaining correct (cap - used) legacy tunnel switch hs =
      spent cap used legacy tunnel switch hs := by
  induction hs generalizing used with
  | nil => rfl
  | cons h tail ih =>
    simp [remaining, spent, show correct.spend = true by rfl, Nat.sub_eq_zero_iff_le, Nat.sub_sub, step, ih]

theorem checked (cap : Nat) (grant legacy tunnel switch : Bool) (hs : List Hint) :
    project correct cap grant legacy tunnel switch hs = spec cap grant legacy tunnel switch hs := by
  cases hs with
  | nil => rfl
  | cons h tail =>
    cases grant <;> exact balance cap _ legacy tunnel switch (h :: tail)

-- Index order matches Rules. Each probe compares the full event trace,
-- not just the final action. The two cancellation conditions can coincide.
def witness (rules : Rules) (i : Nat) : Bool :=
  let test := fun grant legacy hs =>
    project rules 1 grant legacy false false hs == spec 1 grant legacy false false hs
  match i with
  | 0 => test true false [{}]
  | 1 => test false false [{}, {}]
  | 2 => test false true [{metadata := false}]
  | 3 => test false false [{flushOK := false}]
  | 4 => test false false [{canceled := true, expired := true}]
  | 5 => test false false [{expired := true}]
  | _ => false

def conforms (rules : Rules) : Bool := (List.range 6).all (witness rules)

-- Check the callback cap directly, without using the spent-slot model.
private theorem stepBound (legacy : Bool) (h : Hint) (rest : Trace) :
    (projectStep correct legacy h rest).count .callback ≤ rest.count .callback + 1 := by
  cases h with
  | mk m w f c e =>
    cases legacy <;> cases m <;> cases w <;> cases f <;> cases c <;> cases e <;>
      simp [projectStep, correct, List.count_cons]

private theorem remainingBound (left : Nat) (legacy tunnel switch : Bool) (hs : List Hint) :
    (remaining correct left legacy tunnel switch hs).count .callback ≤ left := by
  induction hs generalizing left with
  | nil => cases switch <;> exact Nat.zero_le _
  | cons h tail ih =>
    cases left with
    | zero => cases tunnel <;> exact Nat.zero_le _
    | succ n =>
      cases tunnel with
      | true => exact Nat.zero_le _
      | false =>
        exact Nat.le_trans (stepBound legacy h (remaining correct n legacy false switch tail))
          (Nat.succ_le_succ (ih n))

theorem callbackBound (cap : Nat) (grant legacy tunnel switch : Bool) (hs : List Hint) :
    (project correct cap grant legacy tunnel switch hs).count .callback ≤
      cap - (if grant then 1 else 0) := by
  cases hs with
  | nil => cases switch <;> exact Nat.zero_le _
  | cons h tail =>
    cases grant <;> exact remainingBound _ legacy tunnel switch (h :: tail)

-- A checker that sees only the terminal decision misses a skipped flush
-- on this successful exchange.
theorem finalAloneMissesFlush :
    let good := spec 1 false false false false [{}]
    let bad := project {correct with flush := false} 1 false false false false [{}]
    bad.getLast? = good.getLast? ∧ bad ≠ good := by decide

-- Natural subtraction saturates. Check that a validated limit covers the
-- earlier grant before using the remaining-slot bound in machine code.
theorem validatedBudget (cap : Nat) (grant legacy tunnel switch : Bool)
    (hs : List Hint) (positive : 1 ≤ cap) (bounded : cap ≤ 16) :
    let used := if grant then 1 else 0
    let calls := (project correct cap grant legacy tunnel switch hs).count .callback
    used + (cap - used) = cap ∧ used + calls ≤ cap ∧ used + calls ≤ 16 := by
  have bound := callbackBound cap grant legacy tunnel switch hs
  cases grant <;> simp only [Bool.false_eq_true, ↓reduceIte] at * <;> omega

theorem zeroLimitMissed :
    (project correct 0 true false false false [{}]).count .callback ≤ 0 - 1 ∧
    ¬ (1 + (project correct 0 true false false false [{}]).count .callback ≤ 0) := by decide

-- One admitted upload can cross workers any finite number of times.
-- Each resume reparses the same head. Reaching the hint loop assumes
-- that any required 100 write and flush succeeded.
def sends (firstOnly resumed expect chunks positiveSize : Bool) : Bool :=
  (!firstOnly || !resumed) && expect && (chunks || positiveSize)

def grants (firstOnly : Bool) (resumes : Nat) (expect chunks positiveSize : Bool) : Nat :=
  (sends firstOnly false expect chunks positiveSize).toNat +
    resumes * (sends firstOnly true expect chunks positiveSize).toNat

-- The loop reconstructs the debit from the head, independent of which
-- worker reaches it. Relate that debit to the count of actual grants.
theorem uploadBudget (resumes cap : Nat) (expect chunks positiveSize legacy tunnel switch : Bool)
    (hs : List Hint) (positive : 1 ≤ cap) (bounded : cap ≤ 16) :
    let debit := expect && (chunks || positiveSize)
    let sent := grants true resumes expect chunks positiveSize
    sent = debit.toNat ∧
      sent + (project correct cap debit legacy tunnel switch hs).count .callback ≤ cap := by
  let debit := expect && (chunks || positiveSize)
  have count : grants true resumes expect chunks positiveSize = debit.toNat := by
    simp [grants, sends, debit]
  have bound := (validatedBudget cap debit legacy tunnel switch hs positive bounded).2.1
  refine ⟨count, ?_⟩
  rw [count]
  change debit.toNat + (project correct cap debit legacy tunnel switch hs).count .callback ≤ cap
  revert bound
  cases debit <;> exact id

-- One resume, a chunked upload and a one-slot cap. Checking only the
-- callback trace would miss a duplicate 100 before that trace begins.
def resumeWitness (firstOnly : Bool) (rules : Rules) : Bool :=
  grants firstOnly 1 true true false == 1 &&
    project rules 1 true false false false [{}] == [.refuse]

end HintLoop
