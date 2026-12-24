import TrailerBody
namespace EmitTrailer

def fields : List TrailerPairs.Field := [
  ⟨[120,45,116,114,97,99,101], [97,58,98], by decide, by decide, by decide⟩,
  ⟨[120,45,116,114,97,99,101], [255], by decide, by decide, by decide⟩
]

def writes : List Chunks.Bytes := [[],[0,13,10],[],(List.range 17).map UInt8.ofNat,[]]

#eval TrailerBody.frame (Writes.chunks writes) (TrailerPairs.write fields)
end EmitTrailer
