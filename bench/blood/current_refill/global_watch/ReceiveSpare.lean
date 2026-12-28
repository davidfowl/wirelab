import Std

def copyHead (capacity : Nat) (upload : Bool) : Bool :=
  !upload && decide (capacity ≤ 512)

def remaining (capacity : Nat) : Nat :=
  if capacity ≤ 16384 then capacity else 0

abbrev Bytes := List UInt8

-- Return worker bytes, logical guest bytes, retained guest capacity.
-- Capacity here belongs to the guest, independently of worker capacity.
def enter (capacity : Nat) (upload : Bool) (head spare : Bytes) : Bytes × Bytes × Nat :=
  if copyHead capacity upload then (spare ++ head, [], capacity)
  else (head, [], 0)

theorem loadEmpty (capacity : Nat) (upload : Bool) (head : Bytes) :
    let result := enter capacity upload head []
    result.1 = head ∧ result.2.1 = [] ∧ result.2.2 ≤ 512 ∧
    (upload = true → result.2.2 = 0) := by
  unfold enter copyHead
  cases upload <;> by_cases h : capacity ≤ 512 <;> simp [h]

-- The original upload snapshot still holds the header followed by
-- the body. No body byte already consumed should be replayed.
def park (upload : Bool) (empty snapshot unread : Bytes) (taken : Nat) : Bytes :=
  empty ++ (if upload then snapshot.take taken else []) ++ unread

theorem migrate (a b : Nat) (header consumed unread : Bytes) (upload : Bool) :
    let first := enter a false (header ++ consumed) []
    let saved := park upload first.2.1 first.1 unread header.length
    (enter b upload saved []).1 = (if upload then header else []) ++ unread := by
  dsimp only
  rw [(loadEmpty b upload _).1]
  unfold park
  rw [(loadEmpty a false _).2.1, (loadEmpty a false _).1, List.take_left, List.nil_append]

-- A capacity limit between visits does not bound live or parked data.
theorem aggregate (capacities : List Nat) :
    (capacities.map remaining).sum ≤ capacities.length * 16384 := by
  induction capacities with
  | nil => simp
  | cons c cs ih =>
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    unfold remaining at *
    split <;> omega

def main : IO Unit := do
  for n in [0, 1, 511, 512, 513, 8192, 16383, 16384, 16385] do
    for upload in [false, true] do
      IO.println s!"{n} {upload.toNat} {(copyHead n upload).toNat} {remaining n}"
