import Std

namespace ProgressBounds

-- A common offset can be applied before or after ranking. Equal stamps
-- count with their multiplicity, even when several handlers enter together.
private theorem rankBy (xs : List Nat) (offset t i : Nat)
    (sorted : xs.Pairwise (· ≤ ·)) (h : i < xs.length) :
    xs[i] + offset ≤ t ↔ i < xs.countP (fun x => decide (x + offset ≤ t)) := by
  induction xs generalizing i with
  | nil => simp at h
  | cons x xs ih =>
    obtain ⟨first, tail⟩ := List.pairwise_cons.mp sorted
    by_cases ok : x + offset ≤ t
    · rw [List.countP_cons]
      cases i with
      | zero => simp [ok]
      | succ i => simpa [ok] using ih i tail (by simpa using h)
    · have none : (x :: xs).countP (fun y => decide (y + offset ≤ t)) = 0 := by
        apply List.countP_eq_zero.mpr
        intro y hy
        have bound : x ≤ y := by
          rcases List.mem_cons.mp hy with rfl | mem
          · exact Nat.le_refl _
          · exact first y mem
        simp only [decide_eq_true_eq]
        omega
      have mem := List.getElem_mem h
      have bound : x ≤ (x :: xs)[i] := by
        rcases List.mem_cons.mp mem with same | rest
        · exact Nat.le_of_eq same.symm
        · exact first _ rest
      omega

-- The witness list records the real association before identifiers are
-- removed. Every event counted on the right has an earlier event on the left.
private theorem ranked {α : Type} (w : List α) (a b : α → Nat)
    (x y : List Nat) (u v i : Nat)
    (order : ∀ e ∈ w, a e + u ≤ b e + v)
    (px : x.Perm (w.map a)) (py : y.Perm (w.map b))
    (sx : x.Pairwise (· ≤ ·)) (sy : y.Pairwise (· ≤ ·))
    (ix : i < x.length) (iy : i < y.length) :
    x[i] + u ≤ y[i] + v := by
  let t := y[i] + v
  have count : y.countP (fun z => decide (z + v ≤ t)) ≤
      x.countP (fun z => decide (z + u ≤ t)) := by
    rw [py.countP_eq, px.countP_eq, List.countP_map, List.countP_map]
    clear px py
    induction w with
    | nil => simp
    | cons e es ih =>
      have head := order e (by simp)
      have tail := ih (fun q h => order q (List.mem_cons_of_mem _ h))
      simp only [List.countP_cons, Function.comp_apply, decide_eq_true_eq]
      split <;> split <;> omega
  apply (rankBy x u t i sx ix).mpr
  exact Nat.lt_of_lt_of_le ((rankBy y v t i sy iy).mp (Nat.le_refl _)) count

structure Exchange where
  start : Nat
  entry : Nat
  finish : Nat

-- No claim that the three observations of rank i belong to the same peer.
-- Clock alignment, the bijections and causality are assumptions.
theorem anonymous (w : List Exchange) (O : Nat)
    (causal : ∀ e ∈ w, e.start + O ≤ e.entry ∧ e.entry ≤ e.finish + O)
    (starts entries finishes : List Nat)
    (ps : starts.Perm (w.map Exchange.start)) (pe : entries.Perm (w.map Exchange.entry))
    (pf : finishes.Perm (w.map Exchange.finish))
    (ss : starts.Pairwise (· ≤ ·)) (se : entries.Pairwise (· ≤ ·))
    (sf : finishes.Pairwise (· ≤ ·)) (i : Nat)
    (hs : i < starts.length) (he : i < entries.length) (hf : i < finishes.length) :
    starts[i] + O ≤ entries[i] ∧ entries[i] ≤ finishes[i] + O := by
  constructor
  · exact ranked w Exchange.start Exchange.entry starts entries O 0 i
      (fun e h => (causal e h).1) ps pe ss se hs he
  · exact ranked w Exchange.entry Exchange.finish entries finishes 0 O i
      (fun e h => (causal e h).2) pe pf se sf he hf

def classify (lo hi deadline lastStart lastEntry lastFinish : Nat) : String :=
  if lastFinish ≤ deadline then "ontime"
  else if deadline < lastStart then "dispatch"
  else if hi + deadline < lastEntry then "pending"
  else if lastEntry ≤ lo + deadline then "entered"
  else "uncertain"

-- A checked reply at the deadline is on time. A write begun exactly at
-- the deadline has begun, and a handler stamped at the deadline has entered.
-- "Uncertain" witnesses both verdicts within the closed clock interval.
theorem verdict (lo hi d s e f : Nat) (ordered : lo ≤ hi)
    (begun : hi + s ≤ e) (answered : e ≤ lo + f) :
    let r := classify lo hi d s e f
    (r = "ontime" ↔ f ≤ d) ∧
    (r = "dispatch" ↔ d < s) ∧
    (r = "pending" ↔ s ≤ d ∧ ∀ o, lo ≤ o → o ≤ hi → o + d < e) ∧
    (r = "entered" ↔ d < f ∧ ∀ o, lo ≤ o → o ≤ hi → e ≤ o + d) ∧
    (r = "uncertain" ↔
      (∃ o, lo ≤ o ∧ o ≤ hi ∧ o + d < e) ∧
      (∃ o, lo ≤ o ∧ o ≤ hi ∧ e ≤ o + d)) := by
  have pending : (∀ o, lo ≤ o → o ≤ hi → o + d < e) ↔ hi + d < e := by
    constructor
    · exact fun h => h hi ordered (Nat.le_refl _)
    · intros; omega
  have entered : (∀ o, lo ≤ o → o ≤ hi → e ≤ o + d) ↔ e ≤ lo + d := by
    constructor
    · exact fun h => h lo (Nat.le_refl _) ordered
    · intros; omega
  have after : (∃ o, lo ≤ o ∧ o ≤ hi ∧ o + d < e) ↔ lo + d < e := by
    constructor
    · rintro ⟨o, _, _, _⟩; omega
    · exact fun h => ⟨lo, Nat.le_refl _, ordered, h⟩
  have before : (∃ o, lo ≤ o ∧ o ≤ hi ∧ e ≤ o + d) ↔ e ≤ hi + d := by
    constructor
    · rintro ⟨o, _, _, _⟩; omega
    · exact fun h => ⟨hi, ordered, Nat.le_refl _, h⟩
  simp only [pending, entered, after, before, classify]
  split
  · simp; omega
  split
  · simp; omega
  split
  · simp; omega
  split <;> simp <;> omega

#guard classify 2 4 10 8 12 10 == "ontime"
#guard classify 2 4 10 11 15 13 == "dispatch"
#guard classify 2 4 10 10 15 13 == "pending"
#guard classify 2 4 10 8 12 13 == "entered"
#guard classify 2 4 10 10 14 13 == "uncertain"
#guard classify 3 3 10 10 13 11 == "entered"

end ProgressBounds

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [lo, hi, d, s, e, f] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected lo hi deadline lastStart lastEntry lastFinish")
    if hi < lo ∨ e < hi + s ∨ lo + f < e then
      throw (IO.userError "invalid origin or causal bounds")
    IO.println (ProgressBounds.classify lo hi d s e f)
