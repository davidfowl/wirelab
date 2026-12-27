import Std

namespace LineCursor

-- One incomplete head. Count positions from its first byte. The reference
-- walks the whole prefix forward and remembers the position after each LF.
def walk (pos start : Nat) : List UInt8 → Nat
  | [] => start
  | b :: bs => walk (pos + 1) (if b = 10 then pos + 1 else start) bs

def forward (bytes : List UInt8) := walk 0 0 bytes

theorem walkAppend (left right : List UInt8) (pos start : Nat) :
    walk pos start (left ++ right) =
      walk (pos + left.length) (walk pos start left) right := by
  induction left generalizing pos start with
  | nil => simp [walk]
  | cons b bs ih =>
    simp only [List.cons_append, List.length_cons, walk, ih]
    rw [Nat.add_right_comm, Nat.add_assoc]

-- Reverse lists model descending indices. Charge one comparison for each
-- byte tested, including the LF that stops the search. No charge for an
-- empty suffix. These counts exclude the forward parser and line_step.
def scan (start pos : Nat) : List UInt8 → Nat × Nat
  | [] => (start, 0)
  | b :: bs =>
    if b = 10 then (pos, 1) else
      let p := scan start (pos - 1) bs
      (p.1, p.2 + 1)

theorem scanSpec (rev : List UInt8) (fromPos start : Nat) :
    let p := scan start (fromPos + rev.length) rev
    p.1 = walk fromPos start rev.reverse ∧ p.2 ≤ rev.length := by
  induction rev with
  | nil => simp [scan, walk]
  | cons b bs ih =>
    dsimp only at ih ⊢
    simp only [List.length_cons, List.reverse_cons, walkAppend, List.length_reverse,
      walk, scan, ← Nat.add_assoc, Nat.add_sub_cancel]
    split <;> simp_all

-- Only actions 1 and 2 of line_table.blood can extend the line.
-- After CR neither action is possible. The length check is separate.
def extendsLine (afterCR : Bool) : List UInt8 → Bool
  | [] => true
  | b :: bs =>
    if afterCR then false
    else if b = 13 then extendsLine true bs
    else if b = 9 ∨ (32 ≤ b ∧ b ≠ 127) then extendsLine false bs
    else false

theorem extension (fresh : List UInt8) (afterCR : Bool) (ok : extendsLine afterCR fresh = true)
    (pos start : Nat) : 10 ∉ fresh ∧ walk pos start fresh = start := by
  induction fresh generalizing afterCR pos with
  | nil => simp [walk]
  | cons b bs ih =>
    simp only [extendsLine] at ok
    split at ok
    · contradiction
    · split at ok
      · subst b
        simpa [walk] using ih true ok (pos + 1)
      · split at ok
        · have ne : b ≠ 10 := by intro h; subst b; simp_all
          simpa [walk, ne, Ne.symm ne] using ih false ok (pos + 1)
        · contradiction

def step (fromPos start : Nat) (fresh : List UInt8) (skip : Bool) : Nat × Nat :=
  if skip then (start, 0) else scan start (fromPos + fresh.length) fresh.reverse

def allowed (fresh : List UInt8) (skip : Bool) :=
  skip = true → ∃ afterCR, extendsLine afterCR fresh = true

theorem oneStep (seen fresh : List UInt8) (skip : Bool) (valid : allowed fresh skip) :
    let p := step seen.length (forward seen) fresh skip
    p.1 = forward (seen ++ fresh) ∧ p.2 ≤ fresh.length := by
  simp only [step, forward, walkAppend, Nat.zero_add]
  split
  · obtain ⟨afterCR, ok⟩ := valid (by assumption)
    simp [(extension fresh afterCR ok seen.length (walk 0 0 seen)).2]
  · simpa using scanSpec fresh.reverse seen.length (forward seen)

-- Run arbitrary cuts, including a resumed worker seeing no new data.
-- The caller must preserve the entire ordered prefix and its cursor across
-- handoffs, reset both at each new head, and avoid machine overflow.
abbrev Cut := List UInt8 × Bool
def bytes (cuts : List Cut) := (cuts.map Prod.fst).flatten
def validCuts (cuts : List Cut) := ∀ c ∈ cuts, allowed c.1 c.2

def run (pos start charged : Nat) : List Cut → Nat × Nat
  | [] => (start, charged)
  | (fresh, skip) :: rest =>
    let p := step pos start fresh skip
    run (pos + fresh.length) p.1 (charged + p.2) rest

theorem segmented (cuts : List Cut) (valid : validCuts cuts) (seen : List UInt8) (charged : Nat) :
    let p := run seen.length (forward seen) charged cuts
    p.1 = forward (seen ++ bytes cuts) ∧ p.2 ≤ charged + (bytes cuts).length := by
  induction cuts generalizing seen charged with
  | nil => simp [run, bytes]
  | cons c rest ih =>
    obtain ⟨fresh, skip⟩ := c
    have h := oneStep seen fresh skip (valid (fresh, skip) (by simp))
    dsimp only at h
    have more := ih (fun c hc => valid c (by simp [hc])) (seen ++ fresh)
      (charged + (step seen.length (forward seen) fresh skip).2)
    simp only [run, h.1, bytes, List.map_cons, List.flatten_cons, List.append_assoc,
      List.length_append] at more ⊢
    exact ⟨more.1, by have := more.2; omega⟩

-- lengthens uses the previous line start *before* consuming the next
-- suffix, even if that suffix contains LF. Recompute that same old start
-- with the previous full backward scan and compare the same strict limit.
def exceeds (fromPos start amount limit : Nat) : Bool :=
  decide (fromPos + amount - start > limit)

theorem everyPrefix (cuts : List Cut) (valid : validCuts cuts) (amount limit : Nat) :
    let old := bytes cuts
    let p := run 0 0 0 cuts
    let full := scan 0 old.length old.reverse
    p.1 = forward old ∧ p.2 ≤ old.length ∧
      exceeds old.length p.1 amount limit = exceeds old.length full.1 amount limit := by
  have h := segmented cuts valid [] 0
  have ref := scanSpec (bytes cuts).reverse 0 0
  simp only [List.length_nil, List.nil_append, List.length_reverse, List.reverse_reverse,
    Nat.zero_add, forward, walk] at h ref ⊢
  exact ⟨h.1, h.2, by rw [h.1, ref.1]⟩

-- The stateless alternative keeps the old search only when it can
-- affect the length result. Byte classification still runs separately.
def guarded (seen : List UInt8) (amount limit : Nat) : Bool × Nat :=
  if seen.length + amount > limit then
    let p := scan 0 seen.length seen.reverse
    (exceeds seen.length p.1 amount limit, p.2)
  else (false, 0)

theorem guardSpec (seen : List UInt8) (amount limit : Nat) :
    let p := guarded seen amount limit
    let old := scan 0 seen.length seen.reverse
    p.1 = exceeds seen.length (forward seen) amount limit ∧
    p.1 = exceeds seen.length old.1 amount limit ∧
    p.2 ≤ old.2 ∧ (seen.length + amount ≤ limit → p.2 = 0) := by
  have ref := scanSpec seen.reverse 0 0
  simp only [List.length_reverse, List.reverse_reverse, Nat.zero_add] at ref
  simp only [guarded, exceeds, forward]
  split
  · simp [ref.1]
    <;> omega
  · simp
    <;> omega

-- The offset ends at a completed line. The section budget counts those
-- lines, including their terminators. A pending tail need not fit in it.
-- Assume read_fields has enforced that budget before parking.
theorem compact (cuts : List Cut) (valid : validCuts cuts)
    (held : forward (bytes cuts) ≤ 65536) :
    (UInt32.ofNat (run 0 0 0 cuts).1).toNat = forward (bytes cuts) := by
  rw [(everyPrefix cuts valid 0 0).1, UInt32.toNat_ofNat']
  exact Nat.mod_eq_of_lt (by omega)

-- If the update is skipped across CR | LF, one more byte wrongly trips
-- a three-byte limit. This cut is excluded by the extension hypothesis.
theorem missedUpdate :
    let good := step 2 0 [10] false
    let stale := step 2 0 [10] true
    forward [65, 13, 10] = good.1 ∧ good.1 = 3 ∧
      exceeds 3 good.1 1 3 = false ∧ exceeds 3 stale.1 1 3 = true ∧
      ¬ allowed [10] true := by
  simp [step, scan, forward, walk, exceeds, allowed, extendsLine]

#guard step 3 0 [13, 10, 65] false == (5, 2)
#guard run 0 0 0 [([65, 13], true), ([], false), ([10], false), ([], true)] == (3, 1)

end LineCursor
