import Park

namespace Cross

-- n is accepted before the read and m after. The append is called
-- only on the buffered path. It requests a new capacity iff the old
-- vector is too small or a crossing lacks the normal shared space.
def nextCap (q n c m : Nat) :=
  if q > 258048 ∧ n ≤ 32768 ∧ m > 32768 ∧ c < min 524192 q then
    if m > 524192 then q else min 524192 q
  else Park.grow q c m

inductive Trace (q : Nat) : Nat → Nat → Nat → Prop
  | empty : Trace q 0 0 0
  | accept : Trace q n c p → n ≤ m → m ≤ q → Trace q m (nextCap q n c m) p
  | pause : Trace q n c p → Trace q n (Park.park q n c) (p + if Park.eligible q n c then 1 else 0)

-- The promotion at a pause is still unique. A resumed body cannot
-- need more than one advance from the pause to the normal stage.
theorem safe (h : Trace q n c p) (bench : q ≤ 4194304) :
    Park.bound q n c p ∧ (n ≤ 32768 → c ≤ 262144) := by
  induction h with
  | empty => unfold Park.bound; omega
  | accept _ _ _ ih =>
    unfold Park.bound at *
    unfold nextCap
    split
    · split <;> omega
    · unfold Park.grow
      split
      · omega
      · split
        · omega
        · split
          · omega
          · split <;> omega
  | pause _ ih =>
    unfold Park.bound at *
    unfold Park.park
    split
    · rename_i selected
      unfold Park.eligible at selected
      omega
    · omega

-- Crossing gives exactly the capacity requested from the same
-- prefix at the old local limit, even after a pause and partial reads.
theorem restored (h : Trace q n c p) (bench : q ≤ 4194304)
    (large : q > 258048) (localBefore : n ≤ 32768) (crossed : 32768 < m) (fits : m ≤ q) :
    nextCap q n c m = Park.grow q 32768 m ∧ min 524192 q ≤ nextCap q n c m := by
  have state := safe h bench
  unfold Park.bound at state
  have eq : Park.grow q 32768 m = (if m > 524192 then q else min 524192 q) := by
    unfold Park.grow
    rw [if_neg (by omega)]
    split
    · rfl
    · rw [if_pos ⟨large, crossed⟩]
  rw [eq]
  unfold nextCap
  split
  · split <;> omega
  · unfold Park.grow
    rw [if_pos (by omega)]
    split <;> omega

theorem direct (h : Trace q n c p) (bench : q ≤ 4194304)
    (fits : offer ≤ Park.room q n c - n) (taken : count ≤ offer) :
    nextCap q n c (n + count) = c ∧ (q > 258048 → n ≤ 32768 → n + offer ≤ 32768) := by
  have state := safe h bench
  unfold Park.bound at state
  unfold Park.room at fits
  unfold nextCap Park.grow
  split at fits <;> split <;> split <;> omega

-- With a full first refill after the second pause, the old rule
-- remains short of the 300000-byte target. A small grant never pays.
example : Park.grow 300000 262144 40960 = 262144 ∧
          nextCap 300000 32768 262144 40960 = 300000 ∧
          nextCap 4194304 32768 262144 40960 = 524192 ∧
          nextCap 258048 32768 32768 40960 = 65536 := by decide

-- Probe after the last credit marker, with the first 32768 bytes
-- already decoded. The tail is available as one stream. There is
-- no buffered remainder, further pause or intervening chunk header.
def offers (q length n c window : Nat) : List Nat → List Nat
  | [] => []
  | count :: rest =>
    let left := length - n
    let want := min window left
    let fits := want ≤ Park.room q n c - n
    let request := if fits ∧ left ≥ 8192 ∧ n ≥ 8192 then want else 8192
    let m := n + count
    request :: offers q length m (nextCap q n c m) (min 65536 (max 8192 (2*count))) rest

def resume (q length : Nat) (counts : List Nat) : String :=
  let start := Park.park q 32768 32768
  String.intercalate "," ((offers q length 32768 start 8192 counts).map toString)

end Cross
