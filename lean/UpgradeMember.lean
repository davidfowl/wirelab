import UpgradeFields

namespace UpgradeMember
open StrictLine (Octet Bytes)
open UpgradeFields Upgrade

-- A first-slash reader can leave the complete suffix as one span.
-- The grammar in UpgradeFields.protocol instead splits at every slash.
def split : Bytes → Bytes × Option Bytes
  | [] => ([], none)
  | b :: rest => if b = 47 then ([], some rest) else
      let p := split rest
      (b :: p.1, p.2)

def layout (p : Bytes × Option Bytes) : List Bytes :=
  p.1 :: (match p.2 with | none => [] | some v => parts 47 v)

theorem partition (src : Bytes) : parts 47 src = layout (split src) := by
  induction src with
  | nil => rfl
  | cons b bs ih =>
    by_cases h : b = 47
    · simp [parts, cut, split, layout, h]
    · simp only [parts, layout, List.cons.injEq] at ih
      simp [parts, cut, split, layout, h, ih.1, ih.2]

-- A second slash would have to be a token character in the version.
theorem suffix (v : Bytes) :
    ((cut 47 v).2 = [] → (cut 47 v).1 = v) ∧
    ((cut 47 v).2 ≠ [] → token v = false) := by
  induction v with
  | nil => simp [cut]
  | cons b bs ih =>
    by_cases h : b = 47
    · subst b
      have bad : decide (FieldWire.tchar 47) = false := by decide
      simp [cut, token, bad]
    · simp only [cut, h, ↓reduceIte]
      constructor
      · intro he
        rw [ih.1 he]
      · intro he
        have t := ih.2 he
        cases bs with
        | nil => simp [cut] at he
        | cons c cs =>
          simp only [token, List.isEmpty_cons, Bool.not_false, Bool.true_and] at t
          simp only [token, List.isEmpty_cons, Bool.not_false, Bool.true_and, List.all_cons, Bool.and_false] at *
          rw [t, Bool.and_false]

def parseItem (valid : Octet → Bool) (src : Bytes) : Option Protocol :=
  let (n, v) := split src
  let nonempty := fun xs : Bytes => !xs.isEmpty && xs.all valid
  match v with
  | none => if nonempty n then some ⟨n, none⟩ else none
  | some tail =>
    if nonempty n && nonempty tail then some ⟨n, some tail⟩ else none

theorem grammar (valid : Octet → Bool) (ok : ∀ b, valid b = decide (FieldWire.tchar b))
    (src : Bytes) : parseItem valid src = protocol src := by
  rw [show valid = _ from funext ok]
  unfold protocol parseItem
  rw [partition]
  cases split src with
  | mk n v =>
    cases v with
    | none => simp [layout, token]
    | some tail =>
      have := suffix tail
      by_cases h : (cut 47 tail).2 = []
      · simp [layout, parts, h, this.1 h, token]
      · have bad := this.2 h
        cases hc : (cut 47 tail).2 with
        | nil => contradiction
        | cons a rest =>
          simp only [layout, parts, hc]
          change (if token n && token tail then some (Protocol.mk n (some tail)) else none) = none
          simp [bad]

-- IndexOf returns -1 for an unversioned name. A versioned name
-- must have the slash at the same offset before comparing the spans.
def same (foldBare foldVersioned : Bool) (want got : Protocol) : Bool :=
  let equal := fun fold => if fold = true then
    want.name.map lower == got.name.map lower else want.name == got.name
  match want.version, got.version with
  | none, none => equal foldBare
  | some a, some b =>
    want.name.length == got.name.length && equal foldVersioned && a == b
  | _, _ => false

theorem matchesHit (want got : Protocol) : same true true want got = hit want got := by
  rcases want with ⟨x, a⟩
  rcases got with ⟨y, b⟩
  cases a <;> cases b <;> simp [same, hit]
  by_cases eq : x.map lower = y.map lower
  · have len : x.length = y.length := by simpa using congrArg List.length eq
    simp [eq, len]
  · have miss : (x.map lower == y.map lower) = false := by simp [eq]
    simp [miss]

def member (valid : Octet → Bool) (bare versioned : Bool) (want : Protocol)
    (raw : Bytes) : Option Item := do
  let item := trim raw
  if item.isEmpty then return none
  return some (same bare versioned want (← parseItem valid item))

theorem exact (valid : Octet → Bool) (ok : ∀ b, valid b = decide (FieldWire.tchar b))
    (want : Protocol) : member valid true true want = classify want := by
  funext raw
  simp [member, grammar valid ok, matchesHit, classify]

-- Project successful field deliveries onto the Upgrade accumulator.
-- None marks a valid Connection nomination. Its own state is separate.
def visit (read : Reader) (connection : Cursor → Cursor) (want : Protocol)
    (s : Cursor) (event : Option Bytes) : Option Cursor :=
  match event with
  | none => some (connection s)
  | some raw => read want s raw

theorem project (read : Reader) (connection : Cursor → Cursor)
    (preserve : ∀ s, connection s = s) (want : Protocol) (events : List (Option Bytes)) (s : Cursor) :
    events.foldlM (visit read connection want) s =
    (events.filterMap id).foldlM (read want) s := by
  induction events generalizing s with
  | nil => rfl
  | cons event rest ih =>
    cases event with
    | none => simpa [visit, preserve, List.foldlM_cons] using ih s
    | some line =>
      simp only [List.foldlM_cons, visit, List.filterMap_cons, id_eq]
      cases read want s line <;> simp [ih]

theorem delivery {read : Reader} (h : Refines read) (connection : Cursor → Cursor)
    (preserve : ∀ s, connection s = s) (want : Protocol) (events : List (Option Bytes)) (n : Nat) :
    events.foldlM (visit read connection want) (.noneYet, n) =
    scan want n (events.filterMap id) := by
  rw [project read connection preserve]
  exact compose h want n _

-- Resetting both fields when Connection arrives is invisible if it is
-- always the first field, even with a fully conforming Upgrade reader.
def clear (_ : Cursor) : Cursor := (.noneYet, 16)

theorem firstOnly (read : Reader) (want : Protocol) (lines : List Bytes) :
    (none :: lines.map some).foldlM (visit read clear want) (.noneYet, 16) =
    parse read want 16 lines := by
  have h : ∀ s, (lines.map some).foldlM (visit read clear want) s = lines.foldlM (read want) s := by
    induction lines with
    | nil => intro; rfl
    | cons l ls ih =>
      intro s
      simp only [List.map_cons, List.foldlM_cons, visit]
      cases read want s l <;> simp [ih]
  exact h (.noneYet, 16)

theorem lastLoses {read : Reader} (h : Refines read) :
    let chat : Protocol := ⟨[99,104,97,116], some [65,98]⟩
    let mixed : Bytes := [32,67,104,65,116,47,65,98,9]
    [some mixed, none].foldlM (visit read clear chat) (.noneYet, 16) = some (.noneYet, 16) ∧
    scan chat 16 [mixed] = some (.onlyMatch, 16) := by
  simp only [List.foldlM_cons, List.foldlM_nil, visit, h _ _ _]
  decide

#print axioms firstOnly
#print axioms lastLoses
#print axioms project
#print axioms delivery
#print axioms partition
#print axioms suffix
#print axioms grammar
#print axioms matchesHit
#print axioms exact
end UpgradeMember
