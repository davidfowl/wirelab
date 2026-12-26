import Std

namespace Recovery

-- #257. Quiet RSS readings in KiB. Compare half-run maxima as in
-- bench/soak/run.py, using the exact ratio 11/10 for the growth limit.
def peak (xs : List Nat) : Nat := xs.foldl max 0

def passes (xs : List Nat) : Bool :=
  let half := xs.length / 2
  decide (0 < half ∧ 10 * peak (xs.drop half) ≤ 11 * peak (xs.take half))

-- The quiet_kib column of ../fixed_length/longer/samples.csv.
def observed := [3884, 4936, 5032, 5072, 5112, 5152, 5176, 5224, 5248, 5256, 5264, 5280]

theorem coldMiss :
    passes observed = true ∧ passes (observed.take 3) = false ∧
    peak observed ≤ 67096 := by decide

-- Synthetic control. A late increase can pass both checks even when
-- sampled. A larger increase one round later escapes a 12-round test.
theorem lateRise :
    let flat := List.replicate 11 5000
    let sample := flat ++ [5500]
    passes (sample.take 3) = true ∧ passes sample = true ∧
    5000 < peak sample ∧ passes (sample ++ [5504]) = false := by decide

-- For any observed prefix, including one ending in an arbitrarily long
-- plateau, two continuations obey the same ceiling. One stays at low.
-- The other exceeds the 10% limit relative to low arbitrarily late.
-- This concerns what observations imply without any runtime assumptions.
theorem finiteEvidence (read : Nat → Nat) (count low high ceiling : Nat)
    (within : ∀ i < count, read i ≤ ceiling)
    (room : high ≤ ceiling) (rise : 11 * low < 10 * high) :
    ∃ flat varying : Nat → Nat,
      (∀ i < count, flat i = read i ∧ varying i = read i) ∧
      (∀ i, flat i ≤ ceiling ∧ varying i ≤ ceiling) ∧
      (∀ i ≥ count, flat i = low) ∧
      (∀ t, ∃ i ≥ t, varying i = low ∧ 11 * varying i < 10 * varying (i + 1)) := by
  refine ⟨fun i => if i < count then read i else low,
          fun i => if i < count then read i else if i % 2 = 0 then low else high,
          ?_, ?_, ?_, ?_⟩
  · intro i hi
    simp [hi]
  · intro i
    by_cases hi : i < count
    · simp [hi, within i hi]
    · simp only [if_neg hi]
      split <;> omega
  · intro i hi
    simp [Nat.not_lt.mpr hi]
  · intro t
    refine ⟨2 * (count + t), by omega, ?_⟩
    dsimp only
    repeat' first | omega | split

#print axioms coldMiss
#print axioms lateRise
#print axioms finiteEvidence
end Recovery

-- Check a saved sequence directly so the two thresholds are also evaluated
-- independently of the floating-point calculations in the benchmark.
def main (args : List String) : IO Unit := do
  for arg in args do
    let some readings := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "invalid quiet reading")
    unless readings.length == 12 do
      throw (IO.userError "expected 12 quiet readings")
    let cold := Recovery.passes (readings.take 3)
    IO.println s!"passes {cold} {Recovery.passes readings}"
