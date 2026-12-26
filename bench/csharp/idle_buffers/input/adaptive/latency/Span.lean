import Std

namespace AdaptiveLatency

-- One request in flight, matched by socket and ordinal. Both clocks
-- count the same ticks with independent constant offsets. Signed
-- subtraction exposes negative samples instead of clipping them.
def elapsed (offset start stop : Int) := (stop + offset) - (start + offset)

-- The server starts at the first observed positive read and stops just
-- before invoking the reply write. The client verifies the entire reply.
-- Assume the event order and matching. This arithmetic neither verifies
-- the compiled probes nor attributes either outer leg to a cause.
theorem nested (clientOffset serverOffset start firstRead beforeWrite verified : Int)
    (received : start ≤ firstRead) (handled : firstRead ≤ beforeWrite)
    (replied : beforeWrite ≤ verified) :
    let client := elapsed clientOffset start verified
    let server := elapsed serverOffset firstRead beforeWrite
    0 ≤ server ∧ 0 ≤ client - server ∧
      client - server = (firstRead - start) + (verified - beforeWrite) := by
  dsimp [elapsed]
  omega

-- The write can deliver bytes before the server's continuation runs.
-- A timestamp after await can therefore exceed the client's end time.
example :
    let start : Int := 0
    let firstRead : Int := 1
    let beforeWrite : Int := 2
    let verified : Int := 3
    let resumed : Int := 5
    start ≤ firstRead ∧ firstRead ≤ beforeWrite ∧ beforeWrite ≤ verified ∧
      verified < resumed ∧
      elapsed 0 start verified - elapsed 0 firstRead resumed = -1 := by decide

-- Across one launch, the raw gap from Go's write to C#'s first read
-- includes a fixed clock offset k. The outside time is the residual
-- proved above. Select turns attaining the two observed minima.
theorem legBounds {Turn : Type} (inbound outbound gap outside : Turn → Int)
    (k : Int) (legs : ∀ i, 0 ≤ inbound i ∧ 0 ≤ outbound i)
    (raw : ∀ i, gap i = inbound i + k)
    (total : ∀ i, outside i = inbound i + outbound i)
    (first tight : Turn) (minGap : ∀ i, gap first ≤ gap i)
    (minSlack : ∀ i, outside tight - (gap tight - gap first) ≤
                     outside i - (gap i - gap first)) (i : Turn) :
    let normalized := gap i - gap first
    let slack := outside i - normalized
    let limit := outside tight - (gap tight - gap first)
    let baseline := inbound first
    baseline ≤ inbound i ∧ inbound i = normalized + baseline ∧
      0 ≤ baseline ∧ baseline ≤ limit ∧
      0 ≤ normalized ∧ normalized ≤ inbound i ∧ inbound i ≤ normalized + limit ∧
      0 ≤ slack - limit ∧ slack - limit ≤ outbound i ∧ outbound i ≤ slack := by
  have baselineNonneg := (legs first).1
  have tightNonneg := (legs tight).2
  have firstGap := raw first
  have tightGap := raw tight
  have tightTotal := total tight
  specialize raw i
  specialize total i
  specialize minGap i
  specialize minSlack i
  dsimp
  omega

end AdaptiveLatency
