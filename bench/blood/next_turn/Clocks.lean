import Std

-- Nanoseconds on one host. The first seven turns refill one place each.
namespace Clocks

def interval : Nat := 100000000
def grace : Nat := 50000000

structure Step where
  accepted : Nat
  finished : Nat
  woke : Nat
  following : Nat

def lag (i n : Nat) (s : Step) : Nat :=
  s.following - max (n + i) s.woke

def valid (last n floor : Nat) : List Step → Bool
  | [] => decide (max (n + grace) floor ≤ last)
  | s :: xs =>
    decide (max (n + grace) floor ≤ s.accepted ∧ s.accepted ≤ s.finished ∧
      s.finished ≤ s.woke ∧ max (n + interval) s.woke ≤ s.following) &&
    valid last s.following (s.finished + interval) xs

def delays (n : Nat) : List Step → List (Nat × Nat)
  | [] => []
  | s :: xs => (lag interval n s, s.finished - s.accepted) :: delays s.following xs

-- Earliest possible eighth accept given the measured intervals alone.
-- The next notice cannot precede either the old notice + interval or
-- the refill. Confirmation and the refill floor must both be respected.
def earliest (i g n t : Nat) : List (Nat × Nat) → Nat
  | [] => t
  | (d, r) :: xs =>
    let f := t + r
    let next := max (n + i) f + d
    earliest i g next (max (next + g) (f + i)) xs

theorem bounded (xs : List Step) (last n floor lo t : Nat)
    (ok : valid last n floor xs = true)
    (hn : lo ≤ n) (ht : t ≤ max (n + grace) floor) :
    earliest interval grace lo t (delays n xs) ≤ last := by
  induction xs generalizing n floor lo t with
  | nil =>
    simp [valid] at ok
    exact Nat.le_trans ht ok
  | cons s xs ih =>
    simp only [valid, Bool.and_eq_true, decide_eq_true_eq] at ok
    simp only [delays, earliest, lag]
    obtain ⟨⟨ha, hf, hw, hv⟩, hrest⟩ := ok
    have boundF : t + (s.finished - s.accepted) ≤ s.finished := by
      have := Nat.le_trans ht ha
      omega
    have boundN : max (lo + interval) (t + (s.finished - s.accepted)) +
        (s.following - max (n + interval) s.woke) ≤ s.following := by
      have h' : max (lo + interval) (t + (s.finished - s.accepted)) ≤ max (n + interval) s.woke :=
        Nat.max_le_of_le_of_le (Nat.le_trans (Nat.add_le_add_right hn interval) (Nat.le_max_left _ _))
          (Nat.le_trans (Nat.le_trans boundF hw) (Nat.le_max_right _ _))
      exact Nat.le_trans (Nat.add_le_add_right h' _) (Nat.le_of_eq (Nat.add_sub_of_le hv))
    exact ih _ _ _ _ hrest boundN (Nat.max_le_of_le_of_le
      (Nat.le_trans (Nat.add_le_add_right boundN grace) (Nat.le_max_left _ _))
      (Nat.le_trans (Nat.add_le_add_right boundF interval) (Nat.le_max_right _ _)))

-- Drop every condition on refill and preceding accept times. The look
-- spacing and the final confirmation give a lower bound on their own.
def looks (i g last n : Nat) : List Step → Bool
  | [] => decide (n + g ≤ last)
  | s :: xs => decide (n + i ≤ s.following) && looks i g last s.following xs

def scanTime (i : Nat) (n : Nat) : List Step → Nat
  | [] => 0
  | s :: xs => lag i n s + scanTime i s.following xs

theorem scanBound (xs : List Step) (i g last n : Nat) (ok : looks i g last n xs = true) :
    n + xs.length * i + g + scanTime i n xs ≤ last := by
  induction xs generalizing n with
  | nil => simpa [looks, scanTime] using ok
  | cons s xs ih =>
    simp only [looks, Bool.and_eq_true, decide_eq_true_eq] at ok
    have step : n + i + (s.following - max (n + i) s.woke) ≤ s.following := by omega
    simp only [List.length_cons, Nat.add_mul, Nat.one_mul, scanTime, lag]
    have h := ih s.following ok.2
    omega

def parse : List Nat → List Step
  | a :: f :: w :: v :: rest => ⟨a, f, w, v⟩ :: parse rest
  | _ => []

end Clocks

open Clocks in
def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some (notice :: last :: times) := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected clock samples")
    let xs := parse times
    unless times.length == 28 && valid last notice 0 xs && looks interval grace last notice xs do
      throw (IO.userError "expected seven ordered turns and a final confirmed accept")
    let ds := delays notice xs
    let base := notice + xs.length * interval + grace
    let scan := base + scanTime interval notice xs
    let fill := base + (ds.map Prod.snd).sum
    IO.println s!"{scan} {fill} {earliest interval grace notice (notice + grace) ds}"
