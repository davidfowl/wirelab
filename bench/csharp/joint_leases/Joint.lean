import Std

namespace Joint

-- A wave begins with eight one-byte uploads and eight blocked generated
-- chunks. Even lanes have a length, odd lanes reserve the chunked maximum.
-- Assume a fresh writer, four hex digits, two CRLFs and the smallest
-- fitting pool bucket. Count held body capacity only, not allocations.
abbrev Lanes := List Nat
def lanes : Lanes := [0, 1, 2, 3, 4, 5, 6, 7]
def debit (i : Nat) := if i % 2 = 0 then 1 else 1024
def capacity (payloads : List Nat) (i : Nat) : Nat :=
  if (payloads[i]?.getD 0) + 8 ≤ 65536 then 65536 else 131072

def total (f : Nat → Nat) := (lanes.map f).sum

private theorem additive (f g : Nat → Nat) :
    total (fun i => f i + g i) = total f + total g := by
  suffices ∀ xs : Lanes, (xs.map (fun i => f i + g i)).sum =
      (xs.map f).sum + (xs.map g).sum from this lanes
  intro xs
  induction xs with
  | nil => rfl
  | cons i xs ih => simp only [List.map_cons, List.sum_cons, ih]; omega

private theorem delta (f g : Nat → Nat) (i n : Nat) (lane : i < 8)
    (here : g i = f i + n) (other : ∀ j, j ≠ i → g j = f j) :
    total g = total f + n := by
  let inc := fun j => if j = i then n else 0
  have points : g = fun j => f j + inc j := by
    funext j
    by_cases h : j = i
    · subst j; simp [inc, here]
    · simp [inc, h, other j h]
  rw [points, additive]
  have hit : total inc = n := by
    have cases : i = 0 ∨ i = 1 ∨ i = 2 ∨ i = 3 ∨ i = 4 ∨ i = 5 ∨ i = 6 ∨ i = 7 := by omega
    rcases cases with rfl|rfl|rfl|rfl|rfl|rfl|rfl|rfl <;> simp [total, lanes, inc]
  rw [hit]

def paid (done : Lanes) (f : Nat → Nat) (i : Nat) := if i ∈ done then f i else 0
def kept (done : Lanes) (f : Nat → Nat) (i : Nat) := if i ∈ done then 0 else f i

theorem balance (done : Lanes) (f : Nat → Nat) :
    total (kept done f) + total (paid done f) = total f := by
  rw [← additive]
  congr 1
  funext i
  by_cases h : i ∈ done <;> simp [kept, paid, h]

theorem budget (done : Lanes) :
    total (kept done debit) + total (paid done debit) = 4100 := by
  rw [balance]
  decide

def available (producers : Lanes) := total (paid producers debit)
def held (payloads : List Nat) (transports : Lanes) :=
  total (kept transports (capacity payloads))
def credit (canceled : Lanes) (i : Nat) := if i ∈ canceled then 0 else 1
def successors (canceled producers : Lanes) := total (paid producers (credit canceled))

-- Only completed transports release their body arrays. In this schedule
-- producers complete at or after their transports. Only then does the
-- request refund become visible, together with any successful successor.
private theorem payment (done : Lanes) (f : Nat → Nat) (i : Nat)
    (lane : i < 8) (fresh : i ∉ done) :
    total (paid (i :: done) f) = total (paid done f) + f i := by
  apply delta _ _ i _ lane
  · simp [paid, fresh]
  · intro j h; simp [paid, h]

theorem transport (payloads : List Nat) (done : Lanes) (i : Nat)
    (lane : i < 8) (fresh : i ∉ done) :
    held payloads (i :: done) + capacity payloads i = held payloads done := by
  unfold held
  have := balance done (capacity payloads)
  have next := balance (i :: done) (capacity payloads)
  rw [payment done _ i lane fresh] at next
  omega

theorem producer (canceled done : Lanes) (i : Nat) (lane : i < 8) (fresh : i ∉ done) :
    available (i :: done) = available done + debit i ∧
    successors canceled (i :: done) = successors canceled done + credit canceled i :=
  ⟨payment done debit i lane fresh, payment done (credit canceled) i lane fresh⟩

def observed (payloads : List Nat) (canceled transports producers : Lanes) :=
  (available producers, held payloads transports, successors canceled producers)

theorem cancel (payloads : List Nat) (canceled transports producers : Lanes) (i : Nat)
    (pending : i ∉ producers) :
    observed payloads (i :: canceled) transports producers =
    observed payloads canceled transports producers := by
  have same : paid producers (credit (i :: canceled)) = paid producers (credit canceled) := by
    funext j
    by_cases h : j = i
    · subst j; simp [paid, pending]
    · simp [paid, credit, h]
  simp [observed, successors, same]

def valid (xs : Lanes) : Bool := decide xs.Nodup && xs.all (· < 8)

def splitAgrees (payloads : List Nat) (canceled transports producers : Lanes)
    (free bytes next : Nat) : Bool :=
  payloads.length == 8 && payloads.all (fun n => n == 65528 || n == 65529) &&
  valid canceled && valid transports && valid producers &&
  producers.all (fun i => transports.contains i) &&
  observed payloads canceled transports producers == (free, bytes, next)

def agrees (payloads : List Nat) (canceled done : Lanes) (free bytes next : Nat) : Bool :=
  splitAgrees payloads canceled done done free bytes next

-- Same exhausted request budget, different body capacity. The request
-- budget neither determines nor upper-bounds these held response bytes.
theorem separation :
    agrees (List.replicate 8 65528) [] [] 0 524288 0 ∧
    agrees (List.replicate 8 65529) [] [] 0 1048576 0 ∧
    4100 < 524288 ∧ 524288 < 1048576 := by decide

example : splitAgrees (List.replicate 8 65528) [1] [1] [] 0 458752 0 := by decide
example : agrees (List.replicate 8 65528) [1] [1] 1024 458752 0 := by decide
example : agrees (List.replicate 8 65528) [1] [1, 0] 1025 393216 1 := by decide
example : ¬ splitAgrees (List.replicate 8 65528) [1] [] [1] 1024 524288 0 := by decide

-- Wave 2 after one canceled transport returns its array. An aggregate
-- snapshot alone cannot establish which write actually finished.
theorem sameSnapshot :
    let sizes := List.replicate 8 65528
    let canceled := [1, 2, 4, 7]
    splitAgrees sizes canceled [1] [] 0 458752 0 ∧
    splitAgrees sizes canceled [7] [] 0 458752 0 := by decide

#print axioms sameSnapshot
#print axioms budget
#print axioms balance
#print axioms transport
#print axioms producer
#print axioms cancel
#print axioms separation
end Joint
