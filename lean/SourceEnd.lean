import SegmentedTrailers
namespace SourceEnd
open Chunks TrailerBody

-- Application blocks are admitted atomically. The Boolean means the
-- producer finished normally. Exhausting the budget is not itself EOF.
def admit (left : Nat) : List Bytes → List Bytes × Bool
  | [] => ([],true)
  | b :: bs =>
    if b.length > left then ([],false)
    else let next := admit (left-b.length) bs
         (b :: next.1,next.2)

theorem exact (ws : List Bytes) (left : Nat) :
    (admit left ws).1.flatten.length ≤ left ∧
    ((admit left ws).2 = true ↔ ws.flatten.length ≤ left) ∧
    ((admit left ws).2 = true → (admit left ws).1 = ws) := by
  induction ws generalizing left with
  | nil => simp [admit]
  | cons b bs ih =>
    rw [admit]
    split
    · simp; omega
    · obtain ⟨h,e,s⟩ := ih (left-b.length)
      simp only [List.flatten_cons,List.length_append]
      exact ⟨by omega,e.trans (by omega),fun ok => congrArg (List.cons b) (s ok)⟩

theorem hexSuffix (n : Nat) (a b : Bytes) : hex n a ++ b = hex n (a ++ b) := by
  conv => lhs; rw [hex]
  conv => rhs; rw [hex]
  split
  · rfl
  · exact hexSuffix (n/16) (digit (n%16) :: a) b
termination_by n
decreasing_by omega

theorem finish (cs : List Chunk) (fields : Bytes) :
    Writes.interrupted cs ++ (48 :: 13 :: 10 :: fields) = frame cs fields := by
  induction cs with
  | nil => rfl
  | cons c cs ih => rw [Writes.interrupted,frame,hexSuffix]; simp [ih]

def wire (ws : List Bytes) (left : Nat) (fs : List TrailerPairs.Field) : Bytes :=
  let r := admit left ws
  if r.2 then frame (Writes.chunks r.1) (TrailerPairs.write fs)
  else Writes.interrupted (Writes.chunks r.1)

theorem over (ws : List Bytes) (left : Nat) (fs : List TrailerPairs.Field)
    (tooBig : left < ws.flatten.length) (packets : List Bytes)
    (sent : packets.flatten = wire ws left fs) (fuel : Nat) :
    SegmentedTrailers.receive fuel [] packets = none := by
  have fail : (admit left ws).2 ≠ true := fun h => Nat.not_le.mpr tooBig ((exact ws left).2.1.mp h)
  simp [wire,fail] at sent
  apply SegmentedTrailers.interruptedPackets (Writes.chunks (admit left ws).1)
    fs packets (48 :: 13 :: 10 :: TrailerPairs.write fs) fuel
  · rw [sent,finish]
  · simp

theorem within (ws : List Bytes) (left : Nat) (fs : List TrailerPairs.Field)
    (fits : ws.flatten.length ≤ left) (packets : List Bytes)
    (sent : packets.flatten = wire ws left fs) :
    SegmentedTrailers.receive ((Writes.chunks ws).length+1) [] packets =
      some (ws.flatten,fs.map (fun f => (f.name,f.value)),[]) := by
  have ok := (exact ws left).2.1.mpr fits
  apply SegmentedTrailers.roundTripPackets
  simpa [wire,ok,(exact ws left).2.2 ok] using sent

#print axioms exact
#print axioms over
#print axioms within
end SourceEnd
