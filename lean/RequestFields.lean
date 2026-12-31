import FramingBridge
import FieldInputs

/-! RFC 9110 §5.1 and RFC 9112 §6.3. Track two names in a request
whose field loop completes. A rejected field need not reach the selector.
The input names are the slices before the first colon. request_fields.py
checks the slices, the two length switches, the IL branches and the stores.
This abstracts successful Count and TransferChain operations to presence.
It does not prove their value grammars or the runtime's span operations. -/
namespace RequestFields
open Wire FieldInputs

abbrev Name := List Nat

def lower (n : Nat) : Nat := if 65 ≤ n ∧ n ≤ 90 then n + 32 else n
def named (name : Name) (expected : String) : Bool :=
  name.map lower == expected.toList.map Char.toNat

-- ProtocolName compares the UTF-8 literal, then Session switches on the
-- returned string. The two switches independently check the width.
def matchesName (name literal key dispatch : Name) (width routed : Nat) : Bool :=
  name.length == width && name.map lower == literal &&
    key.length == routed && key == dispatch

def seesLength (name : Name) : Bool :=
  matchesName name lengthLiteral lengthKey lengthDispatch lengthWidth lengthRoute
def seesTransfer (name : Name) : Bool :=
  matchesName name transferLiteral transferKey transferDispatch transferWidth transferRoute

private theorem width (name literal : Name) (w : Nat) (size : literal.length = w) :
    (name.length == w && name.map lower == literal) = (name.map lower == literal) := by
  by_cases h : name.map lower = literal
  · have eq := congrArg List.length h
    simp only [List.length_map] at eq
    simp [h, eq, size]
  · simp [h]

theorem names (name : Name) :
    seesLength name = named name "content-length" ∧
    seesTransfer name = named name "transfer-encoding" := by
  constructor
  · change ((name.length == lengthWidth && name.map lower == lengthLiteral) && true && true)
      = (name.map lower == lengthLiteral)
    simp only [Bool.and_true]
    exact width _ _ _ rfl
  · change ((name.length == transferWidth && name.map lower == transferLiteral) && true && true)
      = (name.map lower == transferLiteral)
    simp only [Bool.and_true]
    exact width _ _ _ rfl

-- One successful pass can set a bit and cannot clear a previous one.
-- Including repeats overapproximates the lists that can reach Select.
def seen (test : Name → Bool) (fields : List Name) (prior : Bool) : Bool :=
  fields.foldl (fun present name => present || test name) prior

theorem presence (test : Name → Bool) (fields : List Name) (prior : Bool) :
    seen test fields prior = (prior || fields.any test) := by
  induction fields generalizing prior with
  | nil => simp [seen]
  | cons name rest ih =>
    change seen test rest (prior || test name) = _
    rw [ih, List.any_cons, Bool.or_assoc]

-- Push stores present before parsing. The four arms of Finish are
-- indexed by the unsigned interpretation of the IL switch operand.
def finish (present : Bool) (state : Nat) : Option Transfer :=
  match state with
  | 0 => if present then none else some .absent
  | 1 | 3 => some .other
  | 2 => some .chunked
  | _ => none

-- If both names occur in any order and casing, the compiled selector
-- returns Reject (5). TransferChain.Finish may reject or give any
-- non-absent transfer class after Push. Count returns a nonnegative
-- length on success.
theorem conflict (fields : List Name) (state : Nat) (t : Transfer)
    (len : fields.any (fun n => named n "content-length") = true)
    (coding : fields.any (fun n => named n "transfer-encoding") = true)
    (result : finish (seen seesTransfer fields false) state = some t) :
    Selector.execute Observed.code Observed.token Observed.table requestRole
      (Selector.transfer t) (if seen seesLength fields false then validLength else absentLength)
        = some 5 := by
  have ht : t ≠ .absent := by
    rw [presence, show seesTransfer = _ from funext (fun n => (names n).2)] at result
    simp only [Bool.false_or, coding] at result
    unfold finish at result
    intro bad
    subst t
    split at result <;> simp at result
  rw [presence, show seesLength = _ from funext (fun n => (names n).1)]
  simp only [Bool.false_or, len, if_true]
  change Selector.execute _ _ _ (Selector.role .request) _ (Selector.length .valid) = _
  rw [Observed.selectorCorrect, Wire.conflict .request t .valid (.inl rfl) ht (by decide)]
  rfl

#print axioms names
#print axioms presence
#print axioms conflict
end RequestFields
