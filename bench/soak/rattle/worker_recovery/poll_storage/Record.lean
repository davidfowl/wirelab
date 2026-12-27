import Std

namespace PollRecord

-- On the first guest a persistent worker installs a buffer. A direct
-- handoff can repeat the guest step but cannot replace a live buffer.
def install (enabled saved guest : Bool) : Bool :=
  enabled && guest && !saved

def step (enabled saved guest : Bool) : Bool :=
  saved || install enabled saved guest

def allocations (enabled saved : Bool) : List Bool → Nat
  | [] => 0
  | g :: tail =>
    (install enabled saved g).toNat + allocations enabled (step enabled saved g) tail

theorem once (enabled saved : Bool) (guests : List Bool) :
    allocations enabled saved guests + saved.toNat ≤ 1 := by
  induction guests generalizing saved with
  | nil => cases enabled <;> cases saved <;> decide
  | cons g rest ih =>
    have h := ih (step enabled saved g)
    cases enabled <;> cases saved <;> cases g <;>
      simp [allocations, step, install] at h ⊢ <;> omega

-- With maxevents=1 Linux writes one full event on a positive return.
-- No dispatch may inspect storage following a timeout or interrupt.
-- Model its payload by the decoded 64-bit word.
def contents (old : UInt64) (reported : Option UInt64) := reported.getD old

def dispatch (old : UInt64) (reported : Option UInt64) : Option UInt64 :=
  if reported.isSome then some (contents old reported) else none

theorem fresh (before : UInt64) (event : Option UInt64) :
    dispatch before event = event := by
  cases event <;> rfl

example : some (contents 42 none) ≠ dispatch 42 none := by decide

-- Trace projection. A finite wait implies a prior guest. The next
-- indefinite poll also uses that same storage, even after disarming.
def slot (enabled seen : Bool) := (enabled && seen).toNat

theorem retained (enabled seen armed : Bool) :
    slot enabled seen ≤ slot enabled (seen || armed) := by
  cases enabled <;> cases seen <;> cases armed <;> decide

def check (enabled seen : Bool) : List Nat → Bool
  | [] => true
  | x :: xs =>
    let now := seen || x % 2 == 1
    (x / 2 == slot enabled now) && check enabled now xs

-- Every successful check on these encodings requires the observed
-- buffer to match the installed flag for each wait, given the modes.
def encode (enabled seen : Bool) : List Bool → List Nat
  | [] => []
  | finite :: waits =>
    let now := seen || finite
    (2 * slot enabled now + finite.toNat) :: encode enabled now waits

theorem encoded (enabled seen : Bool) (waits : List Bool) :
    check enabled seen (encode enabled seen waits) = true := by
  induction waits generalizing seen with
  | nil => rfl
  | cons w rest ih =>
    cases enabled <;> cases seen <;> cases w <;>
      simp [check, encode, slot, ih]

theorem decoded (enabled seen : Bool) (xs : List Nat)
    (valid : check enabled seen xs = true) :
    xs = encode enabled seen (xs.map fun x => x % 2 == 1) := by
  induction xs generalizing seen with
  | nil => rfl
  | cons x xs ih =>
    simp only [check, Bool.and_eq_true, beq_iff_eq] at valid
    simp only [List.map_cons, encode, List.cons.injEq]
    refine ⟨?_, ih _ valid.2⟩
    have parity : (x % 2 == 1).toNat = x % 2 := by
      by_cases bit : x % 2 = 1
      · simp [bit]
      · have : x % 2 = 0 := by omega
        simp [this]
    rw [parity, ← valid.1]
    omega

-- Assuming no live thread crosses from one heap to another, a
-- single active block prevents the empty-page branch for its page.
-- Other size classes and segments need not be retained.
def empty (carrier : Bool) (others : Nat) := others + carrier.toNat = 0
theorem kept (others : Nat) : ¬empty true others := by simp [empty]

end PollRecord

-- Codes 2*slot + finite. Anonymous slot indices, one list per worker.
def main (args : List String) : IO Unit := do
  for arg in args do
    let some (mode :: waits) := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected mode and waits")
    if mode > 1 || waits.isEmpty || waits.any (· > 3) then
      throw (IO.userError "invalid wait series")
    IO.println (PollRecord.check (mode == 1) false waits)
