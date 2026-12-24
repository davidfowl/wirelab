import DecimalBytes
namespace Decimal
def limit : Nat := 16777216

-- ECMA-335 III. Unsigned checked arithmetic, with the first argument
-- bounded by the server's limit and the second by the digit check.
def eval (n d : Nat) : List Nat → List Nat → Option Nat
  | 0x02 :: rest, s => eval n d rest (n :: s)
  | 0x03 :: rest, s => eval n d rest (d :: s)
  | 0x1f :: k :: rest, s => if k < 128 then eval n d rest (k :: s) else none
  | 0xd9 :: rest, b :: a :: s =>
      if a*b < 2^32 then eval n d rest (a*b :: s) else none
  | 0xd7 :: rest, b :: a :: s =>
      if a+b < 2^32 then eval n d rest ((a+b) :: s) else none
  | [0x2a], [v] => some v
  | _, _ => none

theorem appendExact (n d : Nat) (small : n ≤ limit) (digit : d ≤ 9) :
    eval n d decimalCode [] = some (10*n + d) := by
  unfold limit at small
  have a : n*10 < 2^32 := by omega
  have b : n*10+d < 2^32 := by omega
  simp [decimalCode,eval,a,b,Nat.mul_comm 10 n]

def valid (b : Nat) := 48 ≤ b ∧ b ≤ 57
instance (b : Nat) : Decidable (valid b) := by unfold valid; infer_instance

def step (n b : Nat) : Option Nat :=
  if valid b then
    if n ≤ limit then eval n (b-48) decimalCode [] else some n
  else none

def scan (n : Nat) (bs : List Nat) := bs.foldlM step n
def value (n : Nat) (bs : List Nat) := bs.foldl (fun v b => 10*v + (b-48)) n

-- A result larger than the cap is a rejection marker. The scanner still
-- validates every later byte and never feeds the marker to arithmetic.
def Rel (n v : Nat) := n = v ∨ (limit < n ∧ limit < v)

theorem sound (bs : List Nat) (n v : Nat) (h : Rel n v) :
    (∃ k, scan n bs = some k ∧ Rel k (value v bs)) ↔ ∀ b ∈ bs, valid b := by
  induction bs generalizing n v with
  | nil => exact iff_of_true ⟨n,rfl,h⟩ (by simp)
  | cons b bs ih =>
    by_cases ok : valid b
    · have next : ∃ m, step n b = some m ∧ Rel m (10*v + (b-48)) := by
        unfold step
        rw [if_pos ok]
        unfold valid at ok
        unfold Rel at *
        split
        next small =>
          rw [appendExact _ _ small (by omega)]
          exact ⟨_,rfl,by omega⟩
        next large => exact ⟨n,rfl,by omega⟩
      obtain ⟨m,eq,r⟩ := next
      simp only [scan,List.foldlM_cons,eq,Option.bind_eq_bind,Option.bind_some,
        value,List.foldl_cons,List.forall_mem_cons,ok,true_and]
      exact ih m _ r
    · simp [scan,step,ok]

theorem validBytes (bs : List Nat) (start n : Nat) (h : scan start bs = some n) :
    ∀ b ∈ bs, valid b := by
  induction bs generalizing start with
  | nil => simp
  | cons b bs ih =>
    by_cases ok : valid b
    · rw [List.forall_mem_cons]
      refine ⟨ok,?_⟩
      cases eq : step start b with
      | none => simp [scan,eq] at h
      | some k =>
        apply ih k
        simpa [scan,eq] using h
    · simp [scan,step,ok] at h

def parse (bs : List Nat) : Option Nat := do
  if bs.isEmpty then none else
    let k ← scan 0 bs
    if k ≤ limit then some k else none

theorem parseIff (bs : List Nat) (n : Nat) :
    parse bs = some n ↔ bs ≠ [] ∧ (∀ b ∈ bs, valid b) ∧ value 0 bs = n ∧ n ≤ limit := by
  by_cases empty : bs = []
  · simp [parse,empty]
  have ne : bs.isEmpty = false := by simp [empty]
  have base := sound bs 0 0 (Or.inl rfl)
  cases h : scan 0 bs with
  | none =>
    have bad : ¬ (∀ b ∈ bs, valid b) := by rw [← base]; simp [h]
    simp [parse,ne,h,bad]
  | some k =>
    have ok := validBytes bs 0 k h
    have rel := base.mpr ok
    simp [h,Rel] at rel
    simp [parse,ne,h,empty,ok]
    rw [and_iff_right ok]
    omega

theorem splitScan (s : Nat) (a b : List Nat) :
    scan s (a ++ b) = (scan s a).bind (fun k => scan k b) := by
  simp [scan,List.foldlM_append]

end Decimal
#print axioms Decimal.appendExact
#print axioms Decimal.parseIff

namespace Decimal
-- Each item is one trimmed list member in wire order. An empty item fails.
def consensus : List (List Nat) → Option Nat
  | [] => none
  | b :: bs => do
    let n ← parse b
    if bs.all (fun x => parse x == some n) then some n else none

theorem agree (items : List (List Nat)) (n : Nat) :
    consensus items = some n ↔ items ≠ [] ∧ ∀ b ∈ items, parse b = some n := by
  cases items with
  | nil => simp [consensus]
  | cons b bs =>
    cases h : parse b with
    | none => simp [consensus,h]
    | some k =>
      by_cases eq : k = n
      · subst k
        simp [consensus,h,List.all_eq_true]
      · simp [consensus,h,eq]

theorem disagreement (items : List (List Nat)) (a b : List Nat)
    (ha : a ∈ items) (hb : b ∈ items) (diff : value 0 a ≠ value 0 b) :
    consensus items = none := by
  cases h : consensus items with
  | none => rfl
  | some n =>
    have same := ((agree items n).mp h).2
    have x := ((parseIff a n).mp (same a ha)).2.2.1
    have y := ((parseIff b n).mp (same b hb)).2.2.1
    exact False.elim (diff (x.trans y.symm))

def consume (items : List (List Nat)) (input : List UInt8) := do
  let n ← consensus items
  if n ≤ input.length then some (input.take n, input.drop n) else none

theorem boundary (items : List (List Nat)) (payload suffix : List UInt8)
    (ok : consensus items = some payload.length) :
    consume items (payload ++ suffix) = some (payload,suffix) := by
  simp [consume,ok]

theorem incomplete (items : List (List Nat)) (n : Nat) (input : List UInt8)
    (ok : consensus items = some n) (short : input.length < n) :
    consume items input = none := by
  simp [consume,ok,Nat.not_le.mpr short]

end Decimal
#print axioms Decimal.disagreement
#print axioms Decimal.boundary
