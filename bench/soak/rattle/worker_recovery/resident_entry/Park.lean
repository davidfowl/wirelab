import Std

namespace Park

-- Requested vector capacity, not necessarily physical backing.
def grow (q c n : Nat) : Nat :=
  if n ≤ c then c
  else if n > 524192 then q
  else if q > 258048 ∧ n > 32768 then min 524192 q
  else min (max (max (2*c) 8) n) (if q > 258048 then 32768 else max q 8)

def eligible (q n c : Nat) : Prop :=
  q > 258048 ∧ n ≥ 16384 ∧ c ≤ 32768

instance (q n c) : Decidable (eligible q n c) := by unfold eligible; infer_instance

def park (q n c : Nat) := if eligible q n c then min q 262144 else c

inductive Prefix (q : Nat) : Nat → Nat → Nat → Prop
  | empty : Prefix q 0 0 0
  | accept : Prefix q m c p → m ≤ n → n ≤ q → Prefix q n (grow q c n) p
  | pause : Prefix q n c p → Prefix q n (park q n c) (p + if eligible q n c then 1 else 0)

def bound (q n c p : Nat) : Prop :=
  n ≤ q ∧ n ≤ c ∧ c ≤ max 8 q ∧ c ≤ max 8 (16*n) ∧
  p ≤ 1 ∧ (p = 1 → c > 32768) ∧ (p = 0 → q > 258048 → n ≤ 32768 → c ≤ 32768)

-- A prior promotion cannot be repeated, even when a resumed
-- visit parts without accepting a byte.
theorem bounded (h : Prefix q n c p) (bench : q ≤ 4194304) : bound q n c p := by
  induction h with
  | empty => unfold bound; omega
  | accept _ _ _ ih =>
    unfold bound at *
    unfold grow
    split
    · omega
    · split
      · omega
      · split
        · omega
        · split <;> omega
  | pause _ ih =>
    unfold bound at *
    unfold park
    split
    · rename_i selected
      unfold eligible at selected
      omega
    · omega

-- The pause only changes capacity. The decoded prefix is immutable
-- across the operation under the reserve_exact contract.
theorem first (h : Prefix q n c 0) (bench : q ≤ 4194304) (large : q > 258048)
    (low : n ≥ 16384) (high : n ≤ 32768) : park q n c = min q 262144 := by
  have b := bounded h bench
  unfold bound at b
  have e : eligible q n c := by unfold eligible; omega
  exact if_pos e

def room (q n c : Nat) := if q > 258048 ∧ n ≤ 32768 then min c 32768 else c

theorem direct (h : Prefix q n c p) (bench : q ≤ 4194304)
    (fits : offer ≤ room q n c - n) (taken : count ≤ offer) :
    grow q c (n + count) = c ∧ (q > 258048 → n ≤ 32768 → n + offer ≤ 32768) := by
  have b := bounded h bench
  unfold bound at b
  unfold room at fits
  unfold grow
  split at fits <;> split <;> omega

-- Counterexample to using all the mapped space on a resumed direct read.
example : 32768 ≤ park 300000 16384 16384 - 16384 ∧
    ¬32768 ≤ room 300000 16384 (park 300000 16384 16384) - 16384 := by decide

end Park

-- Use a canonical first capacity n for the archived prefixes. For
-- q > 258048 and n ≤ 32768, first proves promotion is independent
-- of which exact local capacity in [n,32768] the reads produced.
def main (args : List String) : IO Unit := do
  for arg in args do
    let some [q,n] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected grant and prefix")
    if n > 32768 || n > q || q > 4194304 then
      throw (IO.userError "invalid grant or prefix")
    let room := Park.park q n n
    IO.println s!"{room} {Park.park q n room}"
