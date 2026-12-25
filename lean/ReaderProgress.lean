namespace ReaderProgress

-- #97. Time zero precedes the stop command. The first counter sample a
-- follows the host's draining signal. The last, b, precedes the final
-- timestamp finish. Charge the entire possible post-grace tail to waiting.
def lowerBound (queued finish grace : Nat) : Nat :=
  queued - (finish - grace)

-- An ideal cumulative queue clock never goes backwards or counts more
-- than one nanosecond of waiting per elapsed nanosecond. Actual Linux
-- accounting, sample order and clock accuracy are external assumptions.
theorem conservative (q : Nat → Nat)
    (mono : ∀ i j, i ≤ j → q i ≤ q j)
    (rate : ∀ i j, i ≤ j → q j - q i ≤ j - i)
    (start a b finish grace : Nat) (ha : start ≤ a) (hb : b ≤ finish) :
    lowerBound (q b - q a) finish grace ≤ q (start + grace) - q start := by
  unfold lowerBound
  have first := mono start a ha
  by_cases early : b ≤ start + grace
  · have last := mono b (start + grace) early
    omega
  · have tail := rate (start + grace) b (by omega)
    omega

-- A client that resumes after expiry can accumulate arbitrary queue
-- time without waiting even a nanosecond during grace.
example : lowerBound 400 1400 1000 = 0 := by decide

#print axioms conservative
end ReaderProgress
