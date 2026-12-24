import ExtendedBody
namespace EmitExtendedBody
open ExtendedBody ChunkExt

def escapedValue : Extension :=
  ⟨[59,120,61,34,97,92,34,59,255,34], (exactSyntax .boundary _).mp (by decide)⟩
def flag : Extension := ⟨[59,102], (exactSyntax .boundary _).mp (by decide)⟩
def last : Extension := ⟨[59,122,61,34,34], (exactSyntax .boundary _).mp (by decide)⟩
def fields : List TrailerPairs.Field := [
  ⟨[120,45,116,114,97,99,101], [97,58,98], by decide, by decide, by decide⟩,
  ⟨[120,45,116,114,97,99,101], [255], by decide, by decide, by decide⟩
]
def parts : List Part := [
  (⟨[0,13,10],by decide⟩,escapedValue),
  (⟨(List.range 17).map UInt8.ofNat,by decide⟩,flag)
]
#eval frame parts last (TrailerPairs.write fields)
end EmitExtendedBody
