import Std

/- #296. Model of LineStorage, for positive runs and single bytes accepted
   by ReadMore. Assume exclusive leases, disjoint input, successful rents
   of at least the requested size, and return of the old lease only after
   copying. No proof of pool behavior, IL, or the parser's line limit. -/
namespace Growth

def rent (need : Nat) := if need ≤ 256 then 256 else 8192

-- An empty list represents no lease. Contents beyond count are arbitrary.
abbrev Bytes := List UInt8
def storage (old fresh : Bytes) (count need : Nat) : Bytes :=
  if need ≤ old.length then old else old.take count ++ fresh.drop count

def write (buf : Bytes) (count : Nat) (chunk : Bytes) : Bytes :=
  buf.take count ++ chunk ++ buf.drop (count + chunk.length)

theorem append (old fresh chunk : Bytes) (count : Nat)
    (valid : count ≤ old.length) (limit : count + chunk.length ≤ 8192)
    (pool : rent (count + chunk.length) ≤ fresh.length) :
    let need := count + chunk.length
    let buf := storage old fresh count need
    let result := write buf count chunk
    need ≤ buf.length ∧ result.length = buf.length ∧
      result.take need = old.take count ++ chunk := by
  have enough : count + chunk.length ≤ fresh.length := by
    unfold rent at pool
    split at pool <;> omega
  have prefixLen : (old.take count).length = count := by simp [Nat.min_eq_left valid]
  dsimp only
  generalize h : storage old fresh count (count + chunk.length) = buf
  have fits : count + chunk.length ≤ buf.length := by
    rw [← h]
    unfold storage
    split
    · assumption
    · rw [List.length_append, prefixLen, List.length_drop]
      omega
  have same : buf.take count = old.take count := by
    rw [← h]
    unfold storage
    split
    · rfl
    · rw [List.take_append_of_le_length (by omega), List.take_of_length_le (by omega)]
  have size : (old.take count ++ chunk).length = count + chunk.length := by
    rw [List.length_append, prefixLen]
  refine ⟨fits, ?_, ?_⟩
  · unfold write
    rw [same, List.length_append, size, List.length_drop]
    omega
  · unfold write
    rw [same]
    rw [List.take_append_of_le_length (by omega), List.take_of_length_le (by omega)]

-- Initial rent or a replacement. A run never overflows the C# Int32 sum
-- because count + chunk.length is bounded by the logical cap before entry.
theorem minimum (need actual : Nat) (pool : rent need ≤ actual) : 256 ≤ actual := by
  unfold rent at pool
  split at pool <;> omega

-- Once a nonempty lease grows, every later legal append fits until release,
-- even if the pool rounded either capacity up. No bound on actual capacity.
theorem oneGrowth (capacity need actual later : Nat)
    (prior : 256 ≤ capacity) (grow : capacity < need)
    (pool : rent need ≤ actual) (legal : later ≤ 8192) : later ≤ actual := by
  unfold rent at pool
  split at pool <;> omega

-- Dropping the last copied byte at the first growth changes the line.
private def lostByte : Bytes :=
  let old := List.replicate 256 65
  let fresh := List.replicate 8192 0
  write (storage old fresh 255 257) 256 [66]

#guard lostByte.take 257 ≠ List.replicate 256 65 ++ [66]

end Growth
