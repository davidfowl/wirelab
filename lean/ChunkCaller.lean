import ChunkExtIL
import ChunkBytes

namespace ChunkCaller
open ChunkExtIL ChunkBytes
set_option maxRecDepth 4096
set_option maxHeartbeats 1500000

-- Exact Release layout. Names stand for metadata tokens resolved by reflection.
-- The semantic model begins after successful Count, with the suffix unconsumed.
def body (endColumn : Nat) : List Nat :=
  [22,10,43,4,6,23,88,10,6,2,111] ++ ChunkBytes.length ++
  [47,14,2,6,111] ++ charAt ++ [40] ++ hexDigit ++
  [45,229,2,22,6,111] ++ slice ++ [31,16,40] ++ count ++
  [11,22,12,43,34] ++ -- store count, state := 0, branch to length check
  [8,2,6,37,23,88,10,111] ++ charAt ++ [40] ++ classifyByte ++ [40] ++ advance ++
  [12,8,31,9,51,6,115] ++ invalid ++ [122] ++ -- throw on state 9
  [6,2,111] ++ ChunkBytes.length ++ [50,213] ++ -- blt.s to byte step
  [8,22+endColumn,40] ++ advance ++ [44,6,115] ++ invalid ++ [122,7,42]

def column := code[95]?.getD 0 - 22
theorem layout : code = body column := by rfl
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
  if code == body column && column ≤ 8 then run column 0 xs else false

theorem exactCaller (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) :
    accepts xs = true ↔ ChunkExt.grammar (xs.map ChunkExt.classify) := by
  unfold accepts
  rw [if_pos (by decide),endSymbol,earlyThrow _ _ valid,grammarIff _ valid]

#print axioms layout
#print axioms endSymbol
#print axioms earlyThrow
#print axioms exactCaller
end ChunkCaller
