import Std

namespace ByteRanges

-- RFC 9110 §14.1.2. Digits are normalized before this fold.
def number (acc : Nat) (ds : List (Fin 10)) :=
  ds.foldl (fun x d => 10 * x + d.val) acc

def bounded (size acc : Nat) (ds : List (Fin 10)) :=
  ds.foldl (fun x d => min size (10 * x + d.val)) acc

theorem clipped (size acc : Nat) (ds : List (Fin 10)) :
    bounded size (min size acc) ds = min size (number acc ds) := by
  induction ds generalizing acc with
  | nil => rfl
  | cons d ds ih =>
    have h : min size (10 * min size acc + d.val) = min size (10 * acc + d.val) := by omega
    simp only [bounded, number, List.foldl_cons] at ih ⊢
    rw [h, ih]

-- Two upper offsets can both clip to size even when reversed. Check
-- validity independently before clipping (e.g. by comparing significant digits).
inductive Request where
  | closed (first last : Nat)
  | openEnd (first : Nat)
  | suffix (count : Nat)

def valid : Request → Prop
  | .closed a b => a ≤ b
  | _ => True

def satisfiable (n : Nat) : Request → Prop
  | .closed a _ | .openEnd a => a < n
  | .suffix k => 0 < k

def wants (n i : Nat) : Request → Prop
  | .closed a b => i < n ∧ a ≤ i ∧ i ≤ b
  | .openEnd a => i < n ∧ a ≤ i
  | .suffix k => i < n ∧ n ≤ i + k

-- Half-open interval for a single member. The cap applies before addition.
def bounds (n : Nat) : Request → Nat × Nat
  | .closed a b => (min n a, min n (min n b + 1))
  | .openEnd a => (min n a, n)
  | .suffix k => (n - min n k, n)

theorem membership (n i : Nat) (r : Request) :
    ((bounds n r).1 ≤ i ∧ i < (bounds n r).2) ↔ wants n i r := by
  cases r <;> simp only [bounds, wants] <;> omega

theorem safe (n : Nat) (r : Request) (v : valid r) :
    (bounds n r).1 ≤ (bounds n r).2 ∧ (bounds n r).2 ≤ n := by
  cases r <;> simp only [bounds, valid] at * <;> omega

theorem nonempty (n : Nat) (r : Request) (v : valid r) :
    (bounds n r).1 < (bounds n r).2 ↔ n ≠ 0 ∧ satisfiable n r := by
  cases r <;> simp only [bounds, valid, satisfiable] at * <;> omega

example : satisfiable 0 (.suffix 1) ∧ ¬ ∃ i, wants 0 i (.suffix 1) := by
  simp [satisfiable, wants]

def slice (data : List UInt8) (r : Request) :=
  let p := bounds data.length r
  (data.drop p.1).take (p.2 - p.1)

theorem length (data : List UInt8) (r : Request) (v : valid r) :
    (slice data r).length = (bounds data.length r).2 - (bounds data.length r).1 := by
  have h := safe data.length r v
  simp only [slice, List.length_take, List.length_drop]
  omega

theorem bytes (data : List UInt8) (r : Request) (i : Nat) (h : wants data.length i r) :
    (slice data r)[i - (bounds data.length r).1]? = data[i]? := by
  have hx := (membership data.length i r).mpr h
  simp only [slice, List.getElem?_take, List.getElem?_drop]
  split <;> first | omega | congr 1; omega

#print axioms clipped
#print axioms membership
#print axioms nonempty
#print axioms length
#print axioms bytes
end ByteRanges

namespace ByteRanges
inductive Plan where
  | ignore | unsatisfied | selected
  deriving DecidableEq

def row : Plan → Nat
  | .ignore => 0 | .unsatisfied => 1 | .selected => 2

def status (plan : Plan) (allowed : Bool) :=
  if !allowed then 200 else
  match plan with
  | .ignore => 200 | .unsatisfied => 416 | .selected => 206

def cells := [Plan.ignore, .unsatisfied, .selected].flatMap fun p =>
  [false,true].map (status p)

def classify (start stop : Nat) :=
  if start < stop then Plan.selected else Plan.unsatisfied

theorem single (n : Nat) (r : Request) (positive : n ≠ 0) (ok : valid r) :
    (status (classify (bounds n r).1 (bounds n r).2) true = 206 ↔ satisfiable n r) := by
  have h := nonempty n r ok
  unfold classify
  split <;> simp_all [status]

-- A coalesced part contains every requested byte. The gap is bounded per merge.
def near (a b c d : Nat) := a ≤ d + 63 ∧ c ≤ b + 63

theorem merge (a b c d i : Nat) (ab : a < b) (cd : c < d) (gap : near a b c d) :
    ((a ≤ i ∧ i < b ∨ c ≤ i ∧ i < d) → min a c ≤ i ∧ i < max b d) ∧
    max b d - min a c ≤ (b-a) + (d-c) + 63 := by
  unfold near at gap
  omega
#print axioms single
#print axioms merge
end ByteRanges
