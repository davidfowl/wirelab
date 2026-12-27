import Std

namespace Scalar

abbrev Bytes := List UInt8

-- A send accepts exactly the reported prefix of one stable buffer.
-- Zero denotes WouldBlock. A finite trace need not empty the buffer.
inductive Sends : Bytes → List Nat → Bytes → Bytes → Prop where
  | stop (buf : Bytes) : Sends buf [] [] buf
  | step {buf out rest : Bytes} {n : Nat} {ns : List Nat}
      (bound : n ≤ buf.length) (later : Sends (buf.drop n) ns out rest) :
      Sends buf (n :: ns) (buf.take n ++ out) rest

theorem account {buf out rest : Bytes} {ns : List Nat} (h : Sends buf ns out rest) :
    buf = out ++ rest ∧ out.length = ns.sum := by
  induction h with
  | stop => simp
  | @step buf out rest n ns bound _ ih =>
    constructor
    · rw [List.append_assoc, ← ih.1, List.take_append_drop]
    · simp [List.length_take, Nat.min_eq_left bound, ih.2]

-- The first successful short send hands exactly its suffix to the retry loop.
-- Byte counts describe local acceptance, not delivery or eventual progress.
theorem shortSend {buf out rest : Bytes} {sent : Nat} {ns : List Nat}
    (positive : 0 < sent) (short : sent < buf.length)
    (later : Sends (buf.drop sent) ns out rest) :
    buf = (buf.take sent ++ out) ++ rest ∧
    (buf.take sent ++ out).length = sent + ns.sum ∧ 0 < sent + ns.sum := by
  have h := account (Sends.step (buf := buf) (n := sent) (Nat.le_of_lt short) later)
  exact ⟨h.1, by simpa using h.2, by omega⟩

-- Dropping sent - 1 duplicates byte 2 even if the retry first blocks.
theorem duplicate :
    let buf : Bytes := [1, 2, 3]
    let sent : Nat := 2
    Sends (buf.drop (sent - 1)) [0, 2] [2, 3] [] ∧
    buf.take sent ++ [2, 3] ≠ buf := by
  constructor
  · exact Sends.step (n := 0) (by decide)
      (Sends.step (n := 2) (by decide) (Sends.stop []))
  · decide

end Scalar
