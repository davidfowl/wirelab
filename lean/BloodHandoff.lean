import HandoffDecision
import HandoffNumbers

namespace BloodHandoff
open HandoffDecision HandoffNumbers

-- Interpretation of the fixed handoff_gate IR template. bb_0 checks
-- close, bb_4 checks intent, bb_6 and bb_9 test the unsigned status.
-- bb_14 through bb_24 require all four Upgrade conditions.
def gate : Gate := fun tunnel status closing nominated summary framed =>
  if closing then false
  else if tunnel then status >= first && status < limit
  else status == switch && nominated && summary == single && !framed

end BloodHandoff
