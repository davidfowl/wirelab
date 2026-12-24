import CloseIL
import GateIL

namespace CloseUpload

-- The response is already parsed, with 101 handled separately by Head.
-- Model only the first decision for a pending upload on a 100 reply.
def begin (stop nominated : Bool) : Option Nat := do
  let blocked ← CloseIL.refuse 100 stop nominated
  if blocked then none else GateIL.execute false .grant

theorem grantIff (stop nominated : Bool) :
    begin stop nominated = some 1 ↔ stop = false := by
  unfold begin
  rw [CloseIL.exactRule]
  cases stop <;> decide

#print axioms grantIff
end CloseUpload
