import Std

namespace Prefix

def grant : Nat := 4194304
def prefixSize : Nat := 258048

-- One immutable owner per request. A vector is initially local. Crossing
-- the threshold on actual content leases a prefix. Parks do not change n.
inductive Stage | small | staged | owned deriving DecidableEq

def state (n : Nat) : Stage :=
  if n ≤ 8192 then .small else if n ≤ prefixSize then .staged else .owned

def next (before n : Nat) : Nat × Nat :=
  (if before ≤ 8192 ∧ 8192 < n ∧ n ≤ prefixSize then 1 else 0,
   if 8192 < before ∧ before ≤ prefixSize ∧ prefixSize < n then 1 else 0)

theorem park (n : Nat) : next n n = (0, 0) := by
  unfold next
  (repeat' split) <;> first | rfl | omega

-- A decoder append takes at most 8 KiB from the reader. Direct reads
-- already fit. Neither way can skip straight from small to owned.
theorem noSkip (m n : Nat) (small : m ≤ 8192) (span : n ≤ m + 8192) :
    n ≤ prefixSize := by
  unfold prefixSize
  omega

theorem account (m n : Nat) (order : m ≤ n) :
    (if state m = .staged then 1 else 0) + (next m n).1 =
    (if state n = .staged then 1 else 0) + (next m n).2 := by
  unfold state next prefixSize
  (repeat' split) <;> simp_all <;> omega

-- The stage is returned on promotion or on completion, whichever
-- comes first. The counts ignore discarded incomplete requests.
def totals (n : Nat) (done : Bool) : Nat × Nat :=
  (if n > 8192 then 1 else 0,
   if n > prefixSize ∨ (n > 8192 ∧ done) then 1 else 0)

theorem accumulate (m n : Nat) (order : m ≤ n)
    (noJump : m ≤ 8192 → n ≤ prefixSize) :
    (totals m false).1 + (next m n).1 = (totals n false).1 ∧
    (totals m false).2 + (next m n).2 = (totals n false).2 := by
  unfold totals next prefixSize at *
  simp
  constructor <;> (repeat' split) <;> omega

theorem complete (n : Nat) :
    (totals n false).2 + (if state n = .staged then 1 else 0) =
    (totals n true).2 ∧ (totals n true).2 = (totals n true).1 := by
  unfold totals state prefixSize
  simp
  constructor <;> (repeat' split) <;> simp_all <;> omega

-- Counterexample to the previous compact bound. A listener
-- paused immediately after crossing 8 KiB still holds the prefix.
example : state 8193 = .staged ∧ 31 * 8193 < prefixSize := by decide

-- During a copy the new vector and the old prefix can coexist.
-- Bound all active stages and both idle slots in addition to the
-- ordinary charge. Assume each concurrent stage belongs to one
-- live 4 MiB grant. These are slots, not resident memory.
theorem extra (active idle : Nat) (budget : active * grant ≤ 33554432)
    (cache : idle ≤ 2) : (active + idle) * prefixSize ≤ 2580480 := by
  unfold grant at budget
  unfold prefixSize
  omega

theorem payload (before part : List UInt8) :
    (before ++ part).take before.length = before ∧
    (before ++ part).drop before.length = part := by
  simp

-- A full cache has no room for another return. A try_lock miss
-- may also discard one even when capacity remains.
def store (slots idle : Nat) (acquired : Bool) : Nat :=
  if acquired ∧ idle < slots then 1 else 0

theorem bounded (h : idle ≤ slots) (acquired : Bool) :
    idle + store slots idle acquired ≤ slots := by
  unfold store
  split <;> omega

end Prefix

-- Project the counts for one lane after each observed prefix length,
-- before and after its complete framing.
def main (args : List String) : IO Unit := do
  for arg in args do
    let some n := arg.toNat? | throw (IO.userError "invalid length")
    let (taken, given) := Prefix.totals n false
    IO.println s!"{taken} {given} {(Prefix.totals n true).2}"
