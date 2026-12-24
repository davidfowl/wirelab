import InterruptedUpload
import TrailerBody

namespace InterruptedTrailers
open Chunks TrailerBody

theorem appendFields (wire extra : Bytes) (fs : Fields) (tail : Bytes)
    (ok : TrailerPairs.read wire = some (fs,tail)) :
    TrailerPairs.read (wire ++ extra) = some (fs,tail ++ extra) := by
  unfold TrailerPairs.read at *
  rw [Trailers.split]
  cases scan : Trailers.feed (.scanning [] []) wire with
  | done ls rest =>
    rw [Trailers.preserve]
    cases result : ls.mapM (TrailerPairs.separate []) with
    | none => simp [scan,Trailers.publish,result] at ok
    | some pairs =>
      simp [scan,Trailers.publish,result] at ok
      simp [Trailers.publish,result,ok.1,ok.2]
  | _ => simp [scan,Trailers.publish] at ok

theorem appendInput (f more : Nat) (wire extra payload : Bytes) (fs : Fields) (tail : Bytes)
    (ok : parse f wire = some (payload,fs,tail)) :
    parse (f+more) (wire ++ extra) = some (payload,fs,tail ++ extra) := by
  induction f generalizing wire payload with
  | zero => simp [parse] at ok
  | succ f ih =>
    rw [Nat.succ_add,parse]
    rw [parse] at ok
    cases size : readSize wire none with
    | none => simp [size] at ok
    | some pair =>
      obtain ⟨n,rest⟩ := pair
      rw [InterruptedUpload.sizeAppend _ _ _ _ _ size]
      rw [size] at ok
      cases n with
      | zero =>
        cases h : TrailerPairs.read rest with
        | none => simp [h] at ok
        | some pair =>
          obtain ⟨pairs,suffix⟩ := pair
          simp [h] at ok
          simp [appendFields _ extra _ _ h,ok.1,ok.2.1,ok.2.2]
      | succ k =>
        cases hd : rest.drop (k+1) with
        | nil => simp [hd] at ok
        | cons cr after =>
          cases hl : after with
          | nil => simp [hd,hl] at ok
          | cons lf next =>
            rw [hl] at hd
            by_cases hcr : cr = 13
            · subst cr
              by_cases hlf : lf = 10
              · subst lf
                have bound : k+1 ≤ rest.length := by
                  have h := congrArg List.length hd
                  simp at h
                  omega
                cases result : parse f next with
                | none => simp [hd,result] at ok
                | some pair =>
                  obtain ⟨body,pairs,suffix⟩ := pair
                  simp [hd,result] at ok
                  obtain ⟨rfl,rfl,rfl⟩ := ok
                  simp [List.drop_append_of_le_length bound,hd,List.take_append_of_le_length bound,ih _ _ result]
              · simp [hd,hlf] at ok
            · simp [hd,hcr] at ok

theorem everyCut (cs : List Chunk) (fs : List TrailerPairs.Field) (p q : Bytes)
    (cut : p ++ q = frame cs (TrailerPairs.write fs)) (missing : q ≠ []) (f : Nat) :
    parse f p = none := by
  cases result : parse f p with
  | none => rfl
  | some pair =>
    obtain ⟨payload,pairs,tail⟩ := pair
    have more := appendInput f (cs.length+1) p q payload pairs tail result
    have complete := TrailerPairs.pairsAndSuffix fs []
    rw [List.append_nil] at complete
    rw [cut,delegate _ _ _ (by omega),complete] at more
    simp [missing] at more

#print axioms appendFields
#print axioms appendInput
#print axioms everyCut
end InterruptedTrailers
