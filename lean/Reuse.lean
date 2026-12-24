import TrailerBody

namespace Reuse
open Trailers

-- Completion must survive arbitrary continuations with the entire suffix.
theorem properPrefix (ls : List Line) (a b : Bytes)
    (cut : a ++ b = encode ls ++ [13,10]) (more : b ≠ []) :
    publish (feed (.scanning [] []) a) = none := by
  have finish := roundTrip ls []
  rw [List.append_nil, ← cut, split] at finish
  cases h : feed (.scanning [] []) a with
  | done result suffix =>
    rw [h, preserve] at finish
    simp [publish,more] at finish
  | _ => rfl

theorem pendingBody (ws : List Bytes) (fs : List TrailerPairs.Field) (a b : Bytes)
    (cut : a ++ b = TrailerPairs.write fs) (more : b ≠ []) :
    TrailerBody.parse ((Writes.chunks ws).length+1)
      (TrailerBody.frame (Writes.chunks ws) a) = none := by
  rw [TrailerBody.delegate _ _ _ (by omega)]
  unfold TrailerPairs.read
  rw [properPrefix (fs.map TrailerPairs.render) a b cut more]
  rfl
end Reuse
#print axioms Reuse.properPrefix
#print axioms Reuse.pendingBody

-- The missing premise has a concrete counterexample with no trailers.
example : TrailerBody.parse 1 (TrailerBody.frame [] (TrailerPairs.write [])) =
    some ([],[],[]) := by rfl
