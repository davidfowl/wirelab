import Outstanding
import DispatchBytes

namespace DispatchIL
open DispatchBytes

inductive Verb where
  | get | headOnly
  deriving DecidableEq, Repr

-- Recognize straight-line CIL using reflected operand tokens. Locals 2 and
-- 6 hold the old counter and selected method. The increment uses unchecked
-- add, so the arithmetic refinement below requires a signed array bound.
def load (field : List Nat) := [0x02,0x7b] ++ field
def increment (field : List Nat) :=
  load field ++ [0x0c,0x02,0x08,0x17,0x58,0x7d] ++ field

def initial : Option Nat :=
  if startIndex == [0x02,0x16,0x7d] ++ front then some 0 else none

def reopen (i : Nat) : Option Nat :=
  if restart == [0x02] ++ load front ++ [0x7d] ++ issued then some i else none

def issueOK : Bool :=
  issue == load methods ++ increment issued ++ [0x08,0x9a,0x13,6] ++
    load wire ++ [0x11,6] ++ load issued ++ [0x6f] ++ send

-- The interpolated string appends method, " /", decimal request number,
-- then the complete fixed suffix. The extractor resolves both literals.
def writeOK : Bool :=
  writeCall == [0x07,0x1f,38,0x18,0x73] ++ ctor ++ [0x0d,0x12,3] ++
    load sendMethod ++ [0x28] ++ verb ++ [0x12,3,0x72] ++ slash ++
    [0x28] ++ append ++ [0x12,3] ++ load number ++ [0x28] ++ digits ++
    [0x12,3,0x72] ++ ending ++ [0x28] ++ append ++
    [0x12,3,0x28] ++ finish ++ [0x28] ++ write

def argument (expr : List Nat) :=
  load wire ++ load methods ++ expr ++ [0x9a] ++ load live ++
    load output ++ [0x6f] ++ receive

def position (oldest sent : Nat) : Option Nat :=
  if selectCall == argument (load front) then some oldest
  else if selectCall == argument (load issued ++ [0x17,0x59]) then some (sent-1)
  else none

def headFlag (v : Verb) : Option Bool :=
  if readCall == [0x07] ++ load readMethod ++ [0x72] ++ literal ++
      [0x28] ++ equals ++ [0x28] ++ head then
    some (decide (v = (if isHead then .headOnly else .get)))
  else none

def next (i : Nat) : Option Nat :=
  if advance == [0x12,8,0x28] ++ done ++ increment front then
    some ((i+1) % 4294967296)
  else none

def outgoing (queue : List Verb) (i : Nat) : Option (Verb × Nat) :=
  if issueOK && writeOK then queue[i]?.map (fun v => (v,(i+1) % 4294967296))
  else none

def incoming (queue : List Verb) (i sent : Nat) : Option Bool := do
  let j ← position i sent
  let v ← queue[j]?
  headFlag v

theorem start : initial = some 0 := by rfl
theorem fresh (i : Nat) : reopen i = some i := by rfl
theorem sender : (issueOK && writeOK) = true := by rfl
theorem oldest (i sent : Nat) : position i sent = some i := by rfl
theorem method (v : Verb) : headFlag v = some (decide (v = .headOnly)) := by
  cases v <;> rfl

theorem incremented (i : Nat) (bound : i < 2147483647) : next i = some (i+1) := by
  change some ((i+1) % 4294967296) = _
  rw [Nat.mod_eq_of_lt (by omega)]

-- Execute one compiled increment per successful final callback. Calling
-- this exactly once per completion is an assumption on the async driver.
def cursor (i : Nat) : List Outstanding.Event → Option Nat
  | [] => some i
  | .info :: es => cursor i es
  | .fault :: _ => some i
  | .peerClose :: _ => next i
  | .final :: es => (next i).bind fun j => cursor j es

theorem counted (i : Nat) (es : List Outstanding.Event)
    (limit : i + Outstanding.finals es ≤ 2147483647) :
    cursor i es = some (i + Outstanding.finals es) := by
  induction es generalizing i with
  | nil => rfl
  | cons e es ih =>
    cases e with
    | info => exact ih i limit
    | fault => rfl
    | peerClose => exact incremented i (by simp [Outstanding.finals] at limit; omega)
    | final =>
      simp only [Outstanding.finals] at limit ⊢
      rw [cursor,incremented i (by omega),Option.some_bind,ih _ (by omega),Nat.add_assoc]

-- Link a previously sent slot to the first unanswered method in a
-- window, including windows beginning at a nonzero retry offset.
theorem association (prior window later : List Verb) (events : List Outstanding.Event)
    (v : Verb) (rest : List Verb)
    (expected : window.drop (Outstanding.finals events) = v :: rest)
    (bound : (prior ++ window ++ later).length ≤ 2147483647) :
    let i := prior.length + (Outstanding.run window events).delivered.length
    let queue := prior ++ window ++ later
    cursor prior.length events = some i ∧
    reopen i = some i ∧
    i = prior.length + Outstanding.finals events ∧
    outgoing queue i = some (v,i+1) ∧
    incoming queue i (prior.length + window.length) = some (decide (v = .headOnly)) ∧
    next i = some (i+1) := by
  have pending := (Outstanding.ordered window events).2.trans expected
  have count : (Outstanding.run window events).delivered.length = Outstanding.finals events := by
    rw [(Outstanding.ordered window events).1,List.length_take]
    have len := congrArg List.length expected
    rw [List.length_drop,List.length_cons] at len
    omega
  let retired := (Outstanding.run window events).delivered
  have cut : retired ++ v :: rest = window := by
    rw [← pending]; exact Outstanding.recover window events
  have slot : (prior ++ window ++ later)[prior.length + retired.length]? = some v := by
    conv => lhs; arg 1; rw [← cut]
    simp only [List.append_assoc,List.getElem?_append_right (Nat.le_add_right prior.length retired.length),Nat.add_sub_cancel_left]
    simp [List.getElem?_append, Nat.add_sub_cancel_left]
  have limit : prior.length + retired.length < 2147483647 := by
    rw [← cut] at bound
    simp only [List.length_append,List.length_cons] at bound
    omega
  have small : (prior.length + retired.length + 1) % 4294967296 =
      prior.length + retired.length + 1 := Nat.mod_eq_of_lt (by omega)
  dsimp only
  refine ⟨?_,fresh _,congrArg (prior.length + ·) count,?_,?_,incremented _ limit⟩
  · dsimp only [retired] at limit
    rw [count] at limit ⊢
    exact counted _ _ (by omega)
  · unfold outgoing
    rw [show (issueOK && writeOK) = true from sender,if_pos rfl,slot]
    exact congrArg (fun n => some (v,n)) small
  · unfold incoming
    dsimp only [retired] at slot
    simp only [oldest,bind,Option.some_bind,slot,method]

#print axioms start
#print axioms fresh
#print axioms counted
#print axioms sender
#print axioms oldest
#print axioms method
#print axioms incremented
#print axioms association
end DispatchIL
