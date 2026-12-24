import HandoffDecision
import HandoffNumbers
import ConnectPolicy

namespace BloodHandoff
open HandoffDecision HandoffNumbers

-- Interpretation of the fixed handoff_gate IR template. bb_0 checks
-- close, bb_4 checks intent, bb_6 and bb_9 test the unsigned status.
-- bb_14 through bb_24 require all four Upgrade conditions.
def gate : Gate := fun tunnel status closing nominated summary framed =>
  if closing then false
  else if tunnel then status >= first && status < limit
  else status == switch && nominated && summary == single && !framed

-- accept_switch, bb_51 to bb_68. A false close flag skips the
-- exception. The option, intent and unsigned comparisons short-circuit
-- into slot 28 before the xor and the store of the veto in slot 29.
def veto (t : Bool) (s : Nat) (c a : Bool) : Bool :=
  if c then
    let except := if a then (if t then (if close_first ≤ s then decide (s < close_limit)
                                        else false) else false) else false
    !except
  else false

def accepts : ConnectPolicy.Decision := fun t s c a n k f =>
  gate t s (veto t s c a) n k f

end BloodHandoff
