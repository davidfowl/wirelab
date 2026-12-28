import Std

-- The four credits partition into free, sender-held (including failed
-- sends awaiting release), in the FIFO, and dequeued awaiting release.
structure Room where
  free : Nat
  sender : Nat
  queued : Nat
  delayed : Nat

def Room.valid (r : Room) := r.free + r.sender + r.queued + r.delayed = 4
def Room.outside (r : Room) := r.free + r.sender + r.delayed
def left (a b c d : Nat) := 16 - (a + b + c + d)

theorem transitions (r : Room) (h : r.valid) :
    (0 < r.free → Room.valid {r with free := r.free - 1, sender := r.sender + 1}) ∧
    (0 < r.sender → Room.valid {r with sender := r.sender - 1, queued := r.queued + 1}) ∧
    (0 < r.sender → Room.valid {r with sender := r.sender - 1, free := r.free + 1}) ∧
    (0 < r.queued → Room.valid {r with queued := r.queued - 1, delayed := r.delayed + 1}) ∧
    (0 < r.delayed → Room.valid {r with delayed := r.delayed - 1, free := r.free + 1}) := by
  simp only [Room.valid] at *
  omega

-- For any room a, even filling the other rooms cannot deny space for
-- an acquired credit. Delaying a release reduces local credit availability
-- but does not consume a FIFO slot. This makes no claim about closure.
theorem reserved (a b c d : Room) (ha : a.valid) (hb : b.valid)
    (hc : c.valid) (hd : d.valid) :
    let space := left a.queued b.queued c.queued d.queued
    space = a.outside + b.outside + c.outside + d.outside ∧
    4 - a.queued ≤ space ∧
    a.sender + b.sender + c.sender + d.sender ≤ space ∧
    (0 < a.sender → 0 < space) := by
  simp only [Room.valid, left, Room.outside] at *
  omega

-- Three full rooms and a fourth with three enqueued and one in flight
-- make 16 the smallest capacity guaranteeing space under this bound.
theorem minimum (capacity : Nat)
    (space : ∀ a b c d : Room, a.valid → b.valid → c.valid → d.valid →
      0 < a.sender → a.queued + b.queued + c.queued + d.queued < capacity) :
    16 ≤ capacity := by
  let full : Room := ⟨0, 0, 4, 0⟩
  exact space ⟨0, 1, 3, 0⟩ full full full rfl rfl rfl rfl (by decide)

def main : IO Unit := do
  for a in [:5] do
    for b in [:5] do
      for c in [:5] do
        for d in [:5] do
          IO.println s!"{a} {b} {c} {d} {left a b c d}"
