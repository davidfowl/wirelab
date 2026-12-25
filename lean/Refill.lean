import ClockBridge

namespace Refill

def word : Nat := 2^64

-- Summary of the matched mul / add / cmp / adc block. The carry is
-- determined by unsigned comparison with the original low word.
def elapsed (sec ns : Nat) : Nat :=
  let product := sec * 1000000000
  let low := product % word
  let sum := (low + ns) % word
  let high := product / word + (if sum < low then 1 else 0)
  if high % word = 0 then sum else word - 1

theorem saturates (sec ns : Nat) (seconds : sec < word) (fraction : ns < 1000000000) :
    elapsed sec ns = min (sec * 1000000000 + ns) (word - 1) := by
  unfold word at seconds
  unfold elapsed word
  dsimp
  have hi : sec * 1000000000 / 2^64 < 1000000000 := by omega
  split <;> rw [Nat.mod_eq_of_lt (by omega : sec * 1000000000 / 2^64 + _ < 2^64)] <;>
    split <;> omega

-- Budget::remaining branches on unsigned below after saturation.
def sample (limit sec ns : Nat) : Nat :=
  let t := elapsed sec ns
  if t < limit then limit - t else 0

theorem contract (limit sec ns : Nat) (seconds : sec < word) (fraction : ns < 1000000000) :
    clockSpec limit (min (sec * 1000000000 + ns) (word - 1)) (sample limit sec ns) := by
  rw [ClockBridge.unique]
  unfold sample
  rw [saturates sec ns seconds fraction]
  dsimp
  split <;> omega

inductive Event where
  | observe (id : Nat)
  | guard (id : Nat) (live : Bool)
  | refill
  | publish
  | timeout
  | error
  deriving DecidableEq, Repr

abbrev Trace := List Event

-- The guard ID is the origin of the tested register or spill, not
-- necessarily the last call. A second unused call is insufficient.
def complete (live : Bool) : Trace :=
  [.observe 1, .guard 1 true, .refill, .observe 2, .guard 2 live,
    if live then .publish else .timeout]

def checked (paths : List Trace) : Bool :=
  paths.contains (complete true) && paths.contains (complete false) &&
    paths.all fun path => path == complete true || path == complete false

-- A symbolic branch can be taken only if the tested sample fits its guard.
def enabled (first last : Nat) (path : Trace) : Bool :=
  path.all fun event => match event with
    | .guard 1 live => (first != 0) == live
    | .guard 2 live => (last != 0) == live
    | .guard _ _ => false
    | _ => true

theorem decision {paths : List Trace} (valid : checked paths = true)
    (path : Trace) (member : path ∈ paths) (first last : Nat)
    (taken : enabled first last path = true) :
    (path = complete true ↔ (ClockBridge.admit last).isSome) ∧
    (path = complete false ↔ ClockBridge.admit last = none) := by
  simp [checked] at valid
  have shape := valid.2 path member
  rcases shape with h | h <;> rw [h] at taken ⊢ <;>
    simp [complete, enabled, ClockBridge.admit] at taken ⊢ <;>
    exact taken.2

-- The transport returns successfully. The elapsed sample includes all
-- earlier gaps plus this wait. No bound is placed on the number of gaps.
theorem publish_iff {paths : List Trace} (valid : checked paths = true)
    (path : Trace) (member : path ∈ paths)
    (limit first sec ns : Nat) (positive : 0 < limit) (fits : limit < word)
    (seconds : sec < word) (fraction : ns < 1000000000)
    (gaps : List Nat) (observed : gaps.sum = sec * 1000000000 + ns)
    (taken : enabled first (sample limit sec ns) path = true) :
    (path = complete true ↔ (PhaseClock.remaining limit gaps).isSome) ∧
    (path = complete false ↔ PhaseClock.remaining limit gaps = none) := by
  have agree := (ClockBridge.agreement limit positive fits gaps (sample limit sec ns)).mp
    (by rw [observed]; exact contract limit sec ns seconds fraction)
  rw [← agree]
  exact decision valid path member first _ taken

-- At the largest limit a tie must already time out. One more nanosecond
-- crosses the low-word boundary, and must not restore the budget.
example : sample (word - 1) 18446744073 709551614 = 1 := by decide
example : sample (word - 1) 18446744073 709551615 = 0 := by decide
example : sample (word - 1) 18446744073 709551616 = 0 := by decide

-- Both decisions must be represented. Repeated branch combinations are fine.
example : checked [complete true] = false := by decide
example : checked [complete false] = false := by decide
example : checked [complete true, complete false, complete true] = true := by decide

#print axioms saturates
#print axioms contract
#print axioms publish_iff
end Refill
