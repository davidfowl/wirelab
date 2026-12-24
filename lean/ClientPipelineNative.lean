import ClientPipeline
import PipelineInputs

namespace ClientPipelineNative
open ClientPipeline

theorem rattle (closing more buffered : Bool) (result : Nat) :
    pipelineSpec closing more buffered result ↔ result = code (action closing more buffered) := by
  cases closing <;> cases more <;> cases buffered <;> simp [pipelineSpec, action, code]

-- Release CIL branches on more before either load of buffered.
-- The emitted Blood function similarly selects one of four literal codes.
def exact (branch : Bool → Bool → Bool → Nat) : Prop :=
  ∀ closing more buffered, branch closing more buffered = code (action closing more buffered)

theorem cil : exact cilAction := by unfold exact; decide
theorem blood : exact bloodAction := by unfold exact; decide

#print axioms rattle
#print axioms cil
#print axioms blood
end ClientPipelineNative
