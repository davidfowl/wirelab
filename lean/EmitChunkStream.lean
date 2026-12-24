import ChunkStream
namespace EmitChunkStream
open ChunkStream Chunks

def delivered : State → Bytes
  | .size _ _ r | .sizeLF _ _ r | .data _ _ r | .dataLF _ r
  | .lastCR r | .lastLF r | .done r _ => r.reverse
  | .bad => []

def writes : List Bytes := [[],[0,255,13,10],[], "0\r\n\r\nGET / HTTP/1.1\r\n".toUTF8.data.toList, [10],[]]
def wire := encode (Writes.chunks writes) []
def row (i : Nat) :=
  let q := feed (start 4 []) (wire.take i)
  (delivered q, (finish q).isSome)

#eval (wire, (List.range (wire.length + 1)).map row)
end EmitChunkStream
