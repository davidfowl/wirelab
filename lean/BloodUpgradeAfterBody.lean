import UpgradeRule
import RequestEnd
import BloodUpgradeInputs

namespace BloodUpgradeAfterBody
open BloodServerIR BloodUpgradeInputs

-- In the matched request_close body the second branch tests complete XOR mask.
def retire : RequestEnd.Decision := fun closing complete => closing || (complete ^^ mask)

theorem retirement : RequestEnd.Exact retire := by
  unfold RequestEnd.Exact
  decide

-- The caller folds shutdown into req.close after the handler has returned.
-- Only the four argument slots are initialized. Any unknown outcome, even
-- on a path that ought to refuse the switch, makes the equality fail.
def evaluate (code : Graph) (close tunnel connect selected : Bool) : Option Bool :=
  run code 64 0 (fun i => [close, tunnel, connect, selected][i]?)

set_option maxHeartbeats 2000000 in
theorem linked (closing complete draining tunnel connect selected : Bool) :
    evaluate ready (retire closing complete || draining) tunnel connect selected =
      some (decide (UpgradeRule.Eligible closing complete draining tunnel connect selected)) := by
  cases closing <;> cases complete <;> cases draining <;> cases tunnel <;>
    cases connect <;> cases selected <;> decide

-- Assume the reader's completion flag denotes the encoded request boundary.
-- The unread bytes then belong entirely to the selected protocol.
theorem suffix (closing draining tunnel connect selected : Bool)
    (encoded protocol unread : List UInt8) (reads : List (List UInt8))
    (stream : reads.flatten ++ unread = encoded ++ protocol)
    (admitted : evaluate ready (retire closing (RequestEnd.boundary encoded reads) || draining)
      tunnel connect selected = some true) :
    unread = protocol := by
  rw [linked] at admitted
  have ok := of_decide_eq_true (Option.some.inj admitted)
  exact (RequestEnd.suffix retirement closing encoded protocol unread reads stream
    ((retirement _ _).mpr ⟨ok.1, ok.2.1⟩)).2

-- Redirect the closing edge to the same block as the open edge. A test suite
-- confined to completed uploads on live connections cannot see this change.
theorem escapes (tunnel connect selected : Bool) :
    evaluate changed (retire false true) tunnel connect selected =
      evaluate ready (retire false true) tunnel connect selected := by
  cases tunnel <;> cases connect <;> cases selected <;> decide

theorem missingEnd (seen missing : List UInt8) (reads : List (List UInt8))
    (consumed : reads.flatten = seen) (more : missing ≠ []) :
    let stop := retire false (RequestEnd.boundary (seen ++ missing) reads)
    evaluate ready stop false false true = some false ∧
    evaluate changed stop false false true = some true := by
  dsimp only
  rw [RequestEnd.unfinished retirement seen missing reads consumed more]
  decide

#print axioms retirement
#print axioms linked
#print axioms suffix
#print axioms escapes
#print axioms missingEnd
end BloodUpgradeAfterBody
