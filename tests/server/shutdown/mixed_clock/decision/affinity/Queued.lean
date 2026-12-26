import Std

namespace Queued

-- The unread pipe contents at the sample are a prefix of the bytes
-- received afterwards. The observer is the only reader, with no read
-- ahead or byte loss. "line" is the first observed line INCLUDING LF.
theorem complete (queued appended line rest : List UInt8)
    (fifo : queued ++ appended = line ++ rest)
    (enough : line.length ≤ queued.length) :
    queued.take line.length = line := by
  have h := congrArg (List.take line.length) fifo
  simpa [List.take_append_of_le_length enough] using h

-- The report writer returns some time between its printing markers.
-- If the whole first report was in the pipe at the snapshot, the interval
-- from the end of the snapshot to the observer finishing the read
-- is a lower bound on delay since the last byte became available.
theorem delay (published sample checked received : Nat)
    (h₁ : published ≤ sample) (h₂ : sample ≤ checked)
    (h₃ : checked ≤ received) :
    received - checked ≤ received - published := by omega

-- A pending prefix can have the same length as the displayed text.
example :
    let text := "written 2".toUTF8.data.toList
    let line := text ++ [10]
    text.length = 9 ∧ text.take line.length ≠ line := by decide

#print axioms complete
#print axioms delay
end Queued
