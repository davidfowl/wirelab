import Std

namespace Watch

-- One parked candidate. The watch samples now before loading moved, so
-- moved may be newer. Use natural nanoseconds and check u64 sums below.
def poll : Nat := 100_000_000
def quiet : Nat := 1_000_000_000
def bounded : Nat := 600_000_000

def patience (now moved : Nat) :=
  if moved ≠ 0 ∧ now < moved + poll then quiet else poll

-- An extra minimum of zero models the unchanged watcher.
def threshold (extra since now moved : Nat) :=
  max (patience now moved) (if moved ≠ 0 ∧ since ≤ moved then extra else 0)

-- First find the oldest peer under the ordinary rule. Vetoing that peer
-- defers the turn. It does not authorize trying a younger one.
theorem eligible (extra since now moved : Nat) :
    since + threshold extra since now moved ≤ now ↔
    since + patience now moved ≤ now ∧
    ¬ (moved ≠ 0 ∧ since ≤ moved ∧ now - since < extra) := by
  unfold threshold
  split <;> omega

theorem newer (since now moved extra : Nat) (future : now < moved)
    (cap : extra ≤ quiet) : threshold extra since now moved = quiet := by
  unfold threshold patience
  split <;> split <;> omega

-- Same idle peer at both scans, no recent move at either, already idle
-- at client start. Charge poll and grace overshoot and the full response.
-- Ranking, queue presence, claim expiry and final readiness are separate.
theorem budget (since start first second finish m₁ m₂ lag₁ lag₂ reply : Nat)
    (idle : since ≤ start) (ready : max start (since + bounded) ≤ first)
    (order : first ≤ second) (old₁ : m₁ = 0 ∨ m₁ + poll ≤ first)
    (old₂ : m₂ = 0 ∨ m₂ + poll ≤ second)
    (scan : first ≤ max start (since + bounded) + poll + lag₁)
    (grace : second ≤ first + 50_000_000 + lag₂)
    (served : finish ≤ second + reply) (slack : lag₁ + lag₂ + reply < 250_000_000) :
    since + threshold bounded since first m₁ ≤ first ∧
    since + threshold bounded since second m₂ ≤ second ∧ finish < start + quiet := by
  have cap (t m : Nat) (old : m = 0 ∨ m + poll ≤ t) :
      threshold bounded since t m ≤ bounded := by
    unfold threshold patience poll bounded
    unfold poll at old
    split <;> split <;> omega
  have a := cap first m₁ old₁
  have b := cap second m₂ old₂
  unfold bounded poll quiet at *
  omega

def check : List Nat → IO Unit
  | [] => pure ()
  | since :: now :: moved :: rest => do
    unless since ≤ now ∧ now < 2^64 ∧ since + quiet < 2^64 ∧ moved + poll < 2^64 do
      throw (IO.userError "timestamps outside model")
    let allowed := fun extra => decide (since + threshold extra since now moved ≤ now)
    IO.println s!"{patience now moved} {allowed 0} {allowed bounded} {allowed quiet}"
    check rest
  | _ => throw (IO.userError "expected since now moved")

end Watch

def main (args : List String) : IO Unit := do
  let some ns := args.mapM String.toNat? | throw (IO.userError "expected nanoseconds")
  Watch.check ns
