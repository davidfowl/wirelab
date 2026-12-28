import Std

namespace Helper

-- #374. Only the four-room, two-worker configuration. Room labels
-- are cyclic. The owner keeps its registration and its worker tags.
def nextRoom (home : Nat) : Nat := (home + 1) % 4

def borrow (worker : Nat) (localReady remoteReady : Bool) : Bool :=
  worker == 1 && !localReady && remoteReady

def eligible (owner home worker : Nat) : Prop :=
  home < 4 ∧ worker < 2 ∧
    (home = owner ∨ (worker = 1 ∧ nextRoom home = owner))

def tag (owner home worker : Nat) : Nat :=
  if owner = home then worker else 2

theorem dedicated (localReady remoteReady : Bool) :
    borrow 0 localReady remoteReady = false := by
  simp [borrow]

theorem local_first (w : Nat) (remoteReady : Bool) :
    borrow w true remoteReady = false := by
  simp [borrow]

theorem incoming (home : Nat) (bound : home < 4) :
    nextRoom home < 4 ∧ nextRoom home ≠ home ∧
    eligible (nextRoom home) home 1 ∧ tag (nextRoom home) home 1 = 2 := by
  unfold eligible tag nextRoom
  split <;> omega

-- Equal worker identities within one room imply the very same worker,
-- including the wrap from room 3 to room 0.
theorem unique (owner a i b j : Nat)
    (x : eligible owner a i) (y : eligible owner b j)
    (eq : tag owner a i = tag owner b j) : a = b ∧ i = j := by
  unfold eligible nextRoom at x y
  unfold tag at eq
  split at eq <;> split at eq <;> omega

-- Room::claim_word stores index + 1 in the low 16 bits. Nat excludes
-- machine overflow in the timestamp. The tags are separate per room.
theorem claim_id (owner home worker millis : Nat)
    (ok : eligible owner home worker) :
    (millis * 65536 + tag owner home worker + 1) % 65536 =
      tag owner home worker + 1 := by
  unfold eligible at ok
  unfold tag
  split <;> omega

-- Inside::evict increments a 32-bit generation. A hint for that
-- generation cannot apply to the very next use of this same seat.
-- This does not cover hints retained through a complete wrap.
theorem immediate_stale (turn : Nat) :
    (turn + 1) % 4294967296 ≠ turn := by
  omega

end Helper
