import FieldWire
import HandoffDecision
import ServerHandoff

namespace UpgradeFields
open StrictLine (Bytes Octet)
open Upgrade

-- Preserve every empty element, including an empty line and the member
-- after a trailing delimiter. A missing field has no lines at all.
def cut (sep : Octet) : Bytes → Bytes × List Bytes
  | [] => ([], [])
  | b :: bs =>
    let rest := cut sep bs
    if b = sep then ([], rest.1 :: rest.2) else (b :: rest.1, rest.2)

def parts (sep : Octet) (line : Bytes) : List Bytes :=
  let p := cut sep line
  p.1 :: p.2

theorem join (sep : Octet) (x y : Bytes) :
    parts sep (x ++ sep :: y) = parts sep x ++ parts sep y := by
  have aux : cut sep (x ++ sep :: y) = ((cut sep x).1, (cut sep x).2 ++ parts sep y) := by
    induction x with
    | nil => simp [cut, parts]
    | cons b bs ih =>
      by_cases h : b = sep <;> simp [cut, h, ih]
  simp [parts, aux]

def ows (b : Octet) := b == 32 || b == 9

def trim (raw : Bytes) := ((raw.dropWhile ows).reverse.dropWhile ows).reverse

def token (xs : Bytes) := !xs.isEmpty && xs.all (fun b => decide (FieldWire.tchar b))

def lower (b : Octet) : Nat :=
  if 65 ≤ b.val ∧ b.val ≤ 90 then b.val + 32 else b.val

-- RFC 9110 §7.8. A slash requires a version. Only the name folds case.
structure Protocol where
  name : Bytes
  version : Option Bytes

def protocol (src : Bytes) : Option Protocol :=
  match parts 47 src with
  | [n] => if token n then some ⟨n, none⟩ else none
  | [n, v] => if token n && token v then some ⟨n, some v⟩ else none
  | _ => none

def hit (want got : Protocol) : Bool :=
  want.name.map lower == got.name.map lower && want.version == got.version

-- Outer none is a syntax error. Inner none consumes an empty-member slot.
def classify (want : Protocol) (raw : Bytes) : Option Item := do
  let item := trim raw
  if item.isEmpty then return none
  return some (hit want (← protocol item))

abbrev Cursor := State × Nat

def advance (want : Protocol) (s : Cursor) (raw : Bytes) : Option Cursor := do
  match ← classify want raw with
  | some b => return (step s.1 b, s.2)
  | none =>
    match s.2 with
    | 0 => none
    | n+1 => some (s.1, n)

-- The batch rule validates the entire list before computing its summary.
-- The streaming step can instead stop at the first error or quota overrun.
theorem accumulate (want : Protocol) (raw : List Bytes) (s : State) (n : Nat) :
    raw.foldlM (advance want) (s, n) = (do
      let xs ← raw.mapM (classify want)
      let left ← charge n xs
      return (run step s xs, left)) := by
  induction raw generalizing s n with
  | nil => simp [charge, run]
  | cons x xs ih =>
    cases h : classify want x with
    | none => simp [List.foldlM_cons, advance, h]
    | some item =>
      cases item with
      | none =>
        cases n <;> cases tail : xs.mapM (classify want) <;>
          simp [List.foldlM_cons, advance, h, ih, tail, charge, run]
      | some b =>
        cases tail : xs.mapM (classify want) <;>
          simp [List.foldlM_cons, advance, h, ih, tail, charge, run]

def scan (want : Protocol) (budget : Nat) (lines : List Bytes) :=
  (lines.flatMap (parts 44)).foldlM (advance want) (.noneYet, budget)

-- RFC 9110 §5.3. Combining adjacent Upgrade lines with a comma changes
-- neither the answer nor the remaining quota, even when either line is empty.
theorem repeated (want : Protocol) (budget : Nat) (before after : List Bytes) (x y : Bytes) :
    scan want budget (before ++ x :: y :: after) =
    scan want budget (before ++ (x ++ 44 :: y) :: after) := by
  simp [scan, join, List.append_assoc]

theorem exact (want : Protocol) (budget : Nat) (lines : List Bytes) :
    scan want budget lines = (do
      let xs ← (lines.flatMap (parts 44)).mapM (classify want)
      if xs.count none ≤ budget then
        some (summary (values xs), budget - xs.count none)
      else none) := by
  unfold scan
  rw [accumulate]
  cases (lines.flatMap (parts 44)).mapM (classify want) with
  | none => rfl
  | some xs =>
    have eq : run step .noneYet xs = summary (values xs) := by
      simpa using refine [] xs
    by_cases h : xs.count none ≤ budget <;> simp [charged, eq, h]

-- Adapter boundary for a new library. Each call consumes one entire
-- field value. Both the running summary and the remaining quota cross it.
abbrev Reader := Protocol → Cursor → Bytes → Option Cursor

def Refines (read : Reader) : Prop :=
  ∀ want s line, read want s line = (parts 44 line).foldlM (advance want) s

def parse (read : Reader) (want : Protocol) (budget : Nat) (lines : List Bytes) :=
  lines.foldlM (read want) (.noneYet, budget)

theorem compose {read : Reader} (valid : Refines read)
    (want : Protocol) (budget : Nat) (lines : List Bytes) :
    parse read want budget lines = scan want budget lines := by
  unfold parse scan
  generalize (State.noneYet, budget) = initial
  induction lines generalizing initial with
  | nil => rfl
  | cons line lines ih =>
    simp only [List.foldlM_cons, valid want, List.flatMap_cons, List.foldlM_append]
    cases (parts 44 line).foldlM (advance want) initial <;> simp [ih]

theorem combine {read : Reader} (valid : Refines read) (want : Protocol) (budget : Nat)
    (before after : List Bytes) (x y : Bytes) :
    parse read want budget (before ++ x :: y :: after) =
    parse read want budget (before ++ (x ++ 44 :: y) :: after) := by
  rw [compose valid, compose valid, repeated]

-- Project one set of raw field values through both proven adapters in a
-- nominated bodyless GET and an unframed, persistent 101 response.
def decisions (read : Reader) (server : ServerHandoff.Gate) (client : HandoffDecision.Gate)
    (want : Protocol) (budget : Nat) (lines : List Bytes) : Option (Bool × Bool) := do
  let (s, _) ← parse read want budget lines
  return (server false true false false false false true (decide (s = .onlyMatch ∨ s = .mixed)),
          client false 101 false true (index s) false)

theorem roles {read : Reader} (valid : Refines read)
    {server : ServerHandoff.Gate} {client : HandoffDecision.Gate}
    (hs : ServerHandoff.Refines server) (hc : HandoffDecision.Refines client)
    (want : Protocol) (budget : Nat) (lines : List Bytes) :
    decisions read server client want budget lines = (do
      let xs ← (lines.flatMap (parts 44)).mapM (classify want)
      if xs.count none ≤ budget then
        some (decide (some true ∈ xs), decide (values xs = [true]))
      else none) := by
  unfold decisions
  rw [compose valid]
  unfold scan
  rw [accumulate]
  cases (lines.flatMap (parts 44)).mapM (classify want) with
  | none => rfl
  | some xs =>
    by_cases h : xs.count none ≤ budget
    · have a := hs false true false false false false true (ServerHandoff.member [xs])
      have b := hc false 101 false true (HandoffDecision.state [xs]) false
      simp only [ServerHandoff.membership] at a
      simp only [HandoffDecision.classified] at b
      simp [ServerHandoff.member] at a
      simp [HandoffDecision.state] at b
      simp [charged, h]
      constructor
      · apply Bool.eq_iff_iff.mpr
        simp only [decide_eq_true_eq]
        cases e : run step .noneYet xs <;> simpa [e] using a
      · exact Bool.eq_iff_iff.mpr (by simpa only [decide_eq_true_eq] using b)
    · simp [charged, h]

#print axioms compose
#print axioms combine
#print axioms roles
#print axioms join
#print axioms accumulate
#print axioms repeated
#print axioms exact
end UpgradeFields
