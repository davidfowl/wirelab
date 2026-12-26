import Std

namespace Timing

-- src/blood/idle.blood, nanoseconds. The worker reads the clock BEFORE
-- loading moved. A concurrent store can give a value later than now.
def crowd : Nat := 100_000_000
def quiet : Nat := 1_000_000_000
def patience (moved now : Nat) : Nat :=
  if moved ≠ 0 ∧ now < moved + crowd then quiet else crowd

-- Only the timing gate of a successful should_give_up. Exclude BUSY,
-- GIVEN_UP and overflow. Queue, rank, claim and final read are separate.
def allows (mine now moved : Nat) : Bool := decide (
  0 < mine ∧ mine < 2^64 - 1 ∧ mine ≤ now ∧ now < 2^64 ∧
  moved + crowd < 2^64 ∧ patience moved now ≤ now - mine)

theorem short (mine now moved : Nat) (ok : allows mine now moved = true)
    (early : now - mine < quiet) :
    patience moved now = crowd ∧ mine + crowd ≤ now ∧
    (moved = 0 ∨ moved + crowd ≤ now) := by
  simp only [allows, decide_eq_true_eq] at ok
  unfold patience at *
  split <;> rename_i h
  · rw [if_pos h] at ok
    omega
  · rw [if_neg h] at ok
    omega

-- idle_wait needs consecutive choices. No minimum delay between them
-- follows from the poll timeout. Each loads its own moved value.
theorem twice (mine a b ma mb : Nat) (first : allows mine a ma = true)
    (second : allows mine b mb = true) (order : a ≤ b) (early : b - mine < quiet) :
    (ma = 0 ∨ ma + crowd ≤ a) ∧ (mb = 0 ∨ mb + crowd ≤ b) :=
  ⟨(short mine a ma first (by omega)).2.2, (short mine b mb second early).2.2⟩

-- Trial only. A move observed during this idle interval keeps the longer
-- threshold even after that move ages past 100 ms. Compare the same
-- timestamps in both policies. A different run may change the timestamps.
def trialPatience (mine now moved : Nat) : Nat :=
  if 0 < mine ∧ mine ≤ moved then quiet else patience moved now

def trialAllows (mine now moved : Nat) : Bool := decide (
  0 < mine ∧ mine < 2^64 - 1 ∧ mine ≤ now ∧ now < 2^64 ∧
  moved + crowd < 2^64 ∧ trialPatience mine now moved ≤ now - mine)

theorem subset (mine now moved : Nat) (accepted : trialAllows mine now moved = true) :
    allows mine now moved = true := by
  have bound : patience moved now ≤ quiet := by
    unfold patience crowd quiet
    split <;> omega
  simp only [trialAllows, allows, decide_eq_true_eq, trialPatience] at *
  split at accepted <;> omega

theorem rejectBoth (mine a b ma mb : Nat) (active : 0 < mine)
    (order : a ≤ b) (early : b - mine < quiet) (first : mine ≤ ma) (second : mine ≤ mb) :
    trialAllows mine a ma = false ∧ trialAllows mine b mb = false := by
  simp only [trialAllows, trialPatience, if_pos (And.intro active first),
    if_pos (And.intro active second), decide_eq_false_iff_not]
  omega

theorem noMove (mine now : Nat) (active : 0 < mine) :
    trialPatience mine now 0 = crowd ∧ trialAllows mine now 0 = allows mine now 0 := by
  simp [trialAllows, allows, trialPatience, patience, Nat.not_le.mpr active]

-- One unannounced retirement. Assume the final read was empty, the
-- connection closes without another reply, and no independent errors.
-- eof means the client reader can observe EOF. A queued write can arrive
-- after the empty read even when the client woke before selection.
inductive Outcome where
  | noticed
  | lost
  deriving DecidableEq

def consistent (empty eof wake : Nat) (arrival : Option Nat) (outcome : Outcome) : Bool :=
  match arrival, outcome with
  | none, .noticed => decide (empty < eof ∧ eof ≤ wake)
  | some atPeer, .lost => decide (wake < eof ∧ wake ≤ atPeer ∧ empty < atPeer ∧ atPeer < eof)
  | _, _ => false

-- Same 100 ms sleep, same two successful timing gates, different scheduling.
-- The example uses a common clock origin for client and worker events.
theorem schedules :
    let mine := 1_000_000_000
    let delay := 100_000_000
    let selection := mine + 150_000_000
    let empty := selection + 1_000_000
    let eof := selection + 20_000_000
    let early := mine + delay + 49_000_000
    let late := mine + delay + 80_000_000
    delay < 400_000_000 ∧ allows mine (mine + crowd) mine = true ∧
    allows mine selection mine = true ∧ early < selection ∧ selection < late ∧
    consistent empty eof early (some (empty + 1_000_000)) .lost = true ∧
    consistent empty eof late none .noticed = true := by decide

def check (trial : Bool) : List Nat → IO Unit
  | [] => pure ()
  | mine :: now :: moved :: rest => do
    unless allows mine now moved do throw (IO.userError s!"invalid timing {mine} {now} {moved}")
    IO.println (if trial then trialPatience mine now moved else patience moved now)
    check trial rest
  | _ => throw (IO.userError "expected mine now moved")

end Timing

-- lean --run Timing.lean [-- --trial] mine now moved ... prints one threshold
-- per triple. Always validate against the original recorded decision.
def main (args : List String) : IO Unit := do
  let (trial, input) := match args with
    | "--trial" :: rest => (true, rest)
    | _ => (false, args)
  let some stamps := input.mapM String.toNat? | throw (IO.userError "expected nanoseconds")
  if stamps.isEmpty then throw (IO.userError "expected mine now moved")
  Timing.check trial stamps
