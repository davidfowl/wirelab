namespace Preferences

-- RFC 9110 §12.4.2. ASCII octets are represented by their natural values.
def fraction (hi : Nat) (xs : List Nat) : Prop :=
  xs = [] ∨ ∃ ds, xs = 46 :: ds ∧ ds.length ≤ 3 ∧ ∀ d ∈ ds, 48 ≤ d ∧ d ≤ hi

def grammar (q : List Nat) : Prop :=
  (∃ xs, q = 48 :: xs ∧ fraction 57 xs) ∨
  (∃ xs, q = 49 :: xs ∧ fraction 48 xs)

def quality : List Nat → Bool
  | [] => false
  | h :: t =>
    (h == 48 || h == 49) && match t with
    | [] => true
    | dot :: ds => dot == 46 && ds.length ≤ 3 &&
        ds.all (fun d => 48 ≤ d && d ≤ (if h == 49 then 48 else 57))

theorem exact (q : List Nat) : quality q = true ↔ grammar q := by
  cases q with
  | nil => simp [quality, grammar]
  | cons h t =>
    by_cases a : h = 48
    · subst h
      cases t <;> simp [quality, grammar, fraction, List.all_eq_true, and_assoc, exists_and_left]
    by_cases b : h = 49
    · subst h
      cases t <;> simp [quality, grammar, fraction, List.all_eq_true, and_assoc, exists_and_left]
    simp [quality, grammar, a, b]

inductive Member where
  | bare | coding | malformed
  deriving DecidableEq

-- A coding's quoted parameters remain opaque at this layer.
def step : Option Bool → Member → Option Bool
  | none, _ | _, .malformed => none
  | some _, .bare => some true
  | s, .coding => s

def spec (xs : List Member) : Option Bool :=
  if .malformed ∈ xs then none else some (decide (.bare ∈ xs))

theorem next (xs : List Member) (m : Member) :
    step (spec xs) m = spec (xs ++ [m]) := by
  cases m <;> by_cases bad : Member.malformed ∈ xs <;> simp [spec, bad, step]

theorem scan (prior xs : List Member) :
    xs.foldl step (spec prior) = spec (prior ++ xs) := by
  induction xs generalizing prior with
  | nil => simp
  | cons x xs ih => rw [List.foldl_cons, next, ih, List.append_assoc]; rfl

def receive (lines : List (List Member)) :=
  lines.foldl (fun s line => line.foldl step s) (some false)

theorem repeated (lines : List (List Member)) :
    receive lines = spec lines.flatten := by
  have aux (prior : List Member) (ls : List (List Member)) :
      ls.foldl (fun s line => line.foldl step s) (spec prior) =
        spec (prior ++ ls.flatten) := by
    induction ls generalizing prior with
    | nil => simp
    | cons x xs ih => rw [List.foldl_cons, scan, ih, List.append_assoc]; rfl
  simpa [receive, show spec [] = some false from rfl] using aux [] lines

theorem grant (lines : List (List Member)) :
    receive lines = some true ↔
      Member.malformed ∉ lines.flatten ∧ Member.bare ∈ lines.flatten := by
  rw [repeated]
  by_cases h : Member.malformed ∈ lines.flatten <;> simp [spec,h]

#print axioms exact
#print axioms next
#print axioms grant
end Preferences
