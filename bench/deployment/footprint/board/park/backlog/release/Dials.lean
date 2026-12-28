import Std

namespace Dials

-- Nanoseconds since the client started the wave. The dial span includes
-- client scheduling. These clocks do not say when a server accepted.
structure Dial (elapsed : Nat) where
  start : Nat
  finish : Nat
  ordered : start ≤ finish
  bounded : finish ≤ elapsed

structure Counts where
  pending : Nat
  active : Nat
  done : Nat
  slow : Nat
  deriving DecidableEq

-- Count independent predicates. A finish exactly at t is already done.
-- The fourth count measures individual duration, outside the partition.
def one (t : Nat) (d : Dial elapsed) : Counts :=
  ⟨if t < d.start then 1 else 0,
   if d.start ≤ t ∧ t < d.finish then 1 else 0,
   if d.finish ≤ t then 1 else 0,
   if t < d.finish - d.start then 1 else 0⟩

def size (c : Counts) := c.pending + c.active + c.done

theorem exactlyOne (t : Nat) (d : Dial elapsed) : size (one t d) = 1 := by
  have := d.ordered
  unfold size one
  dsimp
  repeat' (split <;> try omega)

def add (t : Nat) (c : Counts) (d : Dial elapsed) : Counts :=
  let x := one t d
  ⟨c.pending + x.pending, c.active + x.active, c.done + x.done, c.slow + x.slow⟩

def count (t : Nat) (ds : List (Dial elapsed)) : Counts :=
  ds.foldl (add t) ⟨0, 0, 0, 0⟩

theorem partition (t : Nat) (ds : List (Dial elapsed)) : size (count t ds) = ds.length := by
  suffices h : ∀ c, size (ds.foldl (add t) c) = size c + ds.length by
    simpa [count, size] using h ⟨0, 0, 0, 0⟩
  induction ds with
  | nil => intro c; simp
  | cons d ds ih =>
    intro c
    rw [List.foldl_cons, ih, List.length_cons]
    have := exactlyOne t d
    simp only [add, size] at *
    omega

-- If no active dial leaves and at least one enters, the count must grow.
private theorem growth (t s : Nat) (ds : List (Dial elapsed))
    (keep : ∀ d ∈ ds, (one t d).active ≤ (one s d).active)
    (a b : Counts) (le : a.active ≤ b.active)
    (gain : a.active < b.active ∨ ∃ d ∈ ds, (one t d).active < (one s d).active) :
    (ds.foldl (add t) a).active < (ds.foldl (add s) b).active := by
  induction ds generalizing a b with
  | nil => simpa using gain
  | cons d ds ih =>
    have head := keep d (by simp)
    rw [List.foldl_cons, List.foldl_cons]
    apply ih (fun x hx => keep x (List.mem_cons_of_mem d hx))
    · exact Nat.add_le_add le head
    rcases gain with before | ⟨x, hx, entered⟩
    · left; simp only [add]; omega
    rcases List.mem_cons.mp hx with rfl | tail
    · left; simp only [add]; omega
    · exact Or.inr ⟨x, tail, entered⟩

-- At capacity, some dial active at t must finish no later than a later
-- start. A zero-duration dial has no active instant and is excluded.
theorem fullAt (t capacity : Nat) (ds : List (Dial elapsed))
    (bounded : ∀ s, (count s ds).active ≤ capacity)
    (full : (count t ds).active = capacity)
    (x : Dial elapsed) (member : x ∈ ds)
    (later : t < x.start) (positive : x.start < x.finish) :
    ∃ d ∈ ds, d.start ≤ t ∧ t < d.finish ∧ d.finish ≤ x.start := by
  apply Classical.byContradiction
  intro none
  have keep : ∀ d ∈ ds, (one t d).active ≤ (one x.start d).active := by
    intro d hd
    have stays : ¬ (d.start ≤ t ∧ t < d.finish ∧ d.finish ≤ x.start) :=
      fun h => none ⟨d, hd, h⟩
    simp only [one]
    repeat' (split <;> try omega)
  have enter : (one t x).active < (one x.start x).active := by
    simp [one, positive, Nat.not_le.mpr later]
  let zero : Counts := ⟨0, 0, 0, 0⟩
  have more : (count t ds).active < (count x.start ds).active :=
    growth t x.start ds keep zero zero (Nat.le_refl _) (.inr ⟨x, member, enter⟩)
  have cap := bounded x.start
  omega

def second := 1000000000

-- A long dial requires a long wave. The converse fails even with no gaps.
theorem longWave (d : Dial elapsed) (slow : second < d.finish - d.start) :
    second < elapsed := by
  have := d.bounded
  omega

example : count second (elapsed := 2 * second)
    [⟨0, second, by decide, by decide⟩, ⟨second, 2 * second, by decide, by decide⟩] =
    ⟨0, 1, 1, 0⟩ := by decide

example : count second (elapsed := 2 * second)
    [⟨0, second + 1, by decide, by decide⟩, ⟨second + 1, 2 * second, by decide, by decide⟩] =
    ⟨1, 1, 0, 1⟩ := by decide

def parse (elapsed : Nat) : List Nat → List (Dial elapsed) → Option (List (Dial elapsed))
  | [], acc => some acc.reverse
  | start :: finish :: rest, acc =>
    if h : start ≤ finish ∧ finish ≤ elapsed then
      parse elapsed rest (⟨start, finish, h.1, h.2⟩ :: acc)
    else none
  | [_], _ => none

end Dials

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some (elapsed :: stamps) := words.mapM String.toNat?
      | throw (IO.userError "expected elapsed and natural dial stamps")
    let some ds := Dials.parse elapsed stamps []
      | throw (IO.userError "expected ordered dial pairs within the wave")
    if ds.isEmpty then throw (IO.userError "empty dial wave")
    let c := Dials.count Dials.second ds
    IO.println s!"{c.pending} {c.active} {c.done} {c.slow}"
