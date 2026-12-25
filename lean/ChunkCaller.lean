import ChunkExtIL
import ChunkPrefix
import ChunkBytes

namespace ChunkCaller
open ChunkExtIL ChunkBytes
set_option maxRecDepth 4096
set_option maxHeartbeats 1500000

-- Exact .NET 11 Release layout. Operands are resolved by method signature.
-- Local 0 is the UInt32 size, local 1 the consumed index, local 2 the DFA state.
def body (formatByte endColumn : Nat) : List Nat :=
  -- IL_0000: reject empty input or a non-hex first octet before parsing.
  [15,0,40] ++ isEmpty ++ [45,16,15,0,22,40] ++ byteAt ++ [71,40] ++ hexDigit ++
  [45,6,115] ++ invalid ++ [122] ++
  -- IL_001f: TryParse(s, &size, &index, format), unsigned size <= 0x1000000.
  -- Failure or an oversized result takes the same Rejection(413) branch.
  [2,18,0,18,1,31,formatByte,40] ++ tryParse ++
  [44,8,6,32,0,0,0,1,54,11,32,157,1,0,0,115] ++ rejection ++ [122] ++
  -- IL_0040: state := 0. Read the byte at the old index, then advance it.
  [22,12,43,36,8,15,0,7,37,23,88,11,40] ++ byteAt ++
  [71,40] ++ classifyByte ++ [40] ++ advance ++
  [12,8,31,9,51,6,115] ++ invalid ++ [122] ++
  -- IL_0068: loop while index < Length. End in column 8 or throw.
  [7,15,0,40] ++ ChunkBytes.length ++ [50,210] ++
  [8,22+endColumn,40] ++ advance ++ [44,6,115] ++ invalid ++ [122,6,42]

def formatByte := code[37]?.getD 0
def column := code[115]?.getD 0 - 22
def limit := (code[47]?.getD 0) + 256 * ((code[48]?.getD 0) +
  256 * ((code[49]?.getD 0) + 256 * (code[50]?.getD 0)))

theorem layout : code = body formatByte column := by rfl
theorem hexFormat : formatByte = 'X'.toNat := by rfl
theorem sizeLimit : limit = 16 * 1024 * 1024 := by rfl
theorem endSymbol : column = 8 := by rfl

def run (k q : Nat) : List Nat → Bool
  | [] => move q k == some 0
  | b::bs => let r := step q b
             if r = 9 then false else run k r bs

theorem earlyThrow (q : Nat) (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) :
    run 8 q xs = (move (xs.foldl step q) 8 == some 0) := by
  induction xs generalizing q with
  | nil => rfl
  | cons b bs ih =>
    have h : ∀ c ∈ bs, c < 256 := fun c hc => valid c (by simp [hc])
    simp only [run, List.foldl_cons]
    split
    · next he => rw [he,stopped bs h]; rfl
    · exact ih _ h

def accepts (xs : List Nat) :=
  if code == body formatByte column && column ≤ 8 then run column 0 xs else false

theorem exactCaller (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) :
    accepts xs = true ↔ ChunkExt.grammar (xs.map ChunkExt.classify) := by
  unfold accepts
  rw [if_pos (by decide),endSymbol,earlyThrow _ _ valid,grammarIff _ valid]

-- Only apply the hexadecimal parser contract to a validated 'X' call.
-- A different format leaves the suffix theorem intact but fails this link.
def chunk (parse : ChunkPrefix.Parser) (xs : List Nat) (n : Nat) : Prop :=
  formatByte = 'X'.toNat ∧ ChunkPrefix.line parse limit accepts xs n

theorem exactChunk (parse : ChunkPrefix.Parser) (h : ChunkPrefix.Contract parse)
    (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) (n : Nat) :
    chunk parse xs n ↔ ChunkPrefix.spec (16 * 1024 * 1024) xs n := by
  unfold chunk
  rw [and_iff_right (by decide), sizeLimit]
  exact ChunkPrefix.exactLine parse h _ (by decide) accepts exactCaller xs valid n

#print axioms layout
#print axioms hexFormat
#print axioms sizeLimit
#print axioms endSymbol
#print axioms earlyThrow
#print axioms exactCaller
#print axioms exactChunk
end ChunkCaller
