import ClientBoundary
import ReuseClauses

namespace ClientReuseGate
open ClientBoundary

-- The wire reader has completed one valid self-delimited or closing
-- reply. Its close signal includes EOF and upload refusal.
theorem exact (closing : Bool) (buffered result : Nat) :
    clientReuseSpec closing buffered result ↔
      result = if !closing && buffered == 0 then 1 else 0 := by
  cases closing <;> cases buffered <;> simp [clientReuseSpec]

-- Rattle only invokes the gate after full delivery. A failed read must
-- already have left the transport unavailable to the caller.
theorem agrees (m : Mode) (h f extra result : Nat) (reads : List Nat)
    (complete : Complete m h f reads.sum)
    (spec : clientReuseSpec (m != .persistent) extra result) :
    result = 1 ↔ ClientReuse.CanSend 1 [classify m h f extra reads] := by
  rw [exact] at spec
  rw [reuse, spec]
  cases m <;> simp [Complete] at complete ⊢ <;> simp [complete]

#print axioms exact
#print axioms agrees
end ClientReuseGate
