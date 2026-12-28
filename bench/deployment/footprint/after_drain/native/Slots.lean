import Std

namespace Slots

-- A trace lists slots newest first. Each step completes one accept, disposal
-- and rearm. Each peer is fresh, identified by its zero-based accept number.
-- No fairness, observed scheduling order or GC behavior is assumed.
def frame (retain : Bool) : List Nat → Nat → Option Nat
  | [], _ => none
  | slot :: past, i =>
    if i = slot then (if retain then some past.length else none)
    else frame retain past i

-- Enumerate the slot budget once. Count direct references only.
def peers (n : Nat) (retain : Bool) (xs : List Nat) :=
  (List.range n).filterMap (frame retain xs)

def visited (n : Nat) (xs : List Nat) :=
  (List.range n).filter (fun i => decide (i ∈ xs))

-- A legal trace uses only slots below n. The independent census then
-- contains each visited slot exactly once, even under arbitrary reuse.
theorem census (n : Nat) (xs : List Nat) (legal : ∀ i ∈ xs, i < n) :
    (visited n xs).Nodup ∧ ∀ i, i ∈ visited n xs ↔ i ∈ xs := by
  constructor
  · exact List.nodup_range.sublist List.filter_sublist
  · intro i
    simp only [visited, List.mem_filter, List.mem_range, decide_eq_true_eq]
    exact ⟨And.right, fun h => ⟨legal i h, h⟩⟩

-- A reference identifies the accept that installed it in this frame.
private theorem origin (xs : List Nat) (i p : Nat) (h : frame true xs i = some p) :
    xs.reverse[p]? = some i := by
  induction xs with
  | nil => simp [frame] at h
  | cons s xs ih =>
    rw [List.reverse_cons]
    by_cases eq : i = s
    · simp [frame, eq] at h
      subst p
      simp [eq]
    · have prev := ih (by simpa [frame, eq] using h)
      rw [List.getElem?_append_left (List.getElem?_eq_some_iff.mp prev).choose, prev]

theorem distinct (n : Nat) (xs : List Nat) : (peers n true xs).Nodup := by
  apply List.Pairwise.filterMap _ _ List.nodup_range
  intro i j ne p hp q hq eq
  subst q
  exact ne (Option.some.inj ((origin xs i p hp).symm.trans (origin xs j p hq)))

-- A duplicate-free subcollection cannot outnumber all accepts.
private theorem size (as bs : List Nat) (nd : as.Nodup) (sub : as ⊆ bs) :
    as.length ≤ bs.length := by
  induction as generalizing bs with
  | nil => simp
  | cons a as ih =>
    obtain ⟨fresh, tail⟩ := List.nodup_cons.mp nd
    have mem : a ∈ bs := sub List.mem_cons_self
    have small := ih (bs.erase a) tail (by
      intro b hb
      have ne : b ≠ a := by rintro rfl; contradiction
      exact (List.mem_erase_of_ne ne).mpr (sub (List.mem_cons_of_mem a hb)))
    rw [List.length_erase_of_mem mem] at small
    have pos := List.length_pos_of_mem mem
    simp only [List.length_cons]
    omega

theorem count (n : Nat) (xs : List Nat) :
    (peers n true xs).length = (visited n xs).length ∧
    (peers n true xs).length ≤ n ∧ (peers n true xs).length ≤ xs.length := by
  have live : ∀ i, (frame true xs i).isSome = decide (i ∈ xs) := by
    intro i
    induction xs with
    | nil => simp [frame]
    | cons s xs ih =>
      by_cases eq : i = s <;> simp [frame, eq, ih]
  have same : (peers n true xs).length = (visited n xs).length := by
    simp only [peers, visited, List.length_filterMap_eq_countP, List.countP_eq_length_filter, live]
  rw [same]
  have sub : List.Sublist (visited n xs) (List.range n) := List.filter_sublist
  refine ⟨rfl, by simpa using sub.length_le, ?_⟩
  apply size _ _ (List.nodup_range.sublist sub)
  intro i hi
  exact of_decide_eq_true (List.mem_filter.mp hi).2

theorem clear (n : Nat) (xs : List Nat) : peers n false xs = [] := by
  have empty : ∀ i, frame false xs i = none := by
    intro i
    induction xs with
    | nil => rfl
    | cons s xs ih => simp [frame, ih]
  simp [peers, funext empty]

end Slots

-- Input is oldest first. Output zero-based peer ordinals in slot order,
-- omitting slots that have not served a peer.
def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line := (← input.getLine).trim
    if line.isEmpty then break
    let fields := (line.splitOn " ").filter (fun token => !token.isEmpty)
    let some (n :: xs) := fields.mapM String.toNat?
      | throw (IO.userError "expected a slot budget and nonnegative slot indices")
    if n == 0 then
      throw (IO.userError "slot budget must be positive")
    if xs.any (fun i => decide (n ≤ i)) then
      throw (IO.userError "slot index must be below the slot budget")
    IO.println (String.intercalate " " ((Slots.peers n true xs.reverse).map toString))
