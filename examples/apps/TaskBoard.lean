import Std

namespace TaskBoard

-- One task on a board with a shared revision counter. Writes to other tasks
-- can put revision ahead of this task's tag. Model tags as numbers before
-- quoting. Assume the counter can advance and the critical section is atomic.
structure Board where
  revision : Nat
  task : Option (Nat × String)

def store (b : Board) (text : String) : Board :=
  let next := b.revision + 1
  ⟨next, some (next, text)⟩

-- RFC 9110 §13.1.1. A failed If-Match returns 412 and leaves the task alone.
def check (b : Board) (seen : Nat) : Bool :=
  b.task.map Prod.fst == some seen

def commit (b : Board) (allowed : Bool) (text : String) : Nat × Board :=
  if allowed then (204, store b text) else (412, b)

def save (b : Board) (seen : Nat) (text : String) : Nat × Board :=
  commit b (check b seen) text

-- Whichever editor acquires the lock first wins. Swapping the two texts
-- covers the other order in check.py. The failed save preserves the winner.
theorem oneWinner (revision tag : Nat) (issued : tag ≤ revision)
    (draft first second : String) :
    let before : Board := ⟨revision, some (tag, draft)⟩
    let winner := store before first
    save before tag first = (204, winner) ∧
    save winner tag second = (412, winner) := by
  have fresh : revision + 1 ≠ tag := by omega
  simp [save, commit, check, store, fresh]

-- If both checks precede either store, the second editor can overwrite
-- the first and both receive 204.
theorem splitCheck :
    let before : Board := ⟨1, some (1, "draft")⟩
    let first := commit before (check before 1) "ship"
    let second := commit first.2 (check before 1) "hold"
    first.1 = 204 ∧ second = (204, ⟨3, some (3, "hold")⟩) := by
  exact ⟨rfl, rfl⟩

-- A successful DELETE removes the representation but keeps the counter.
def erase (b : Board) : Board := { b with task := none }

theorem noReuse (b : Board) (tag : Nat) (issued : tag ≤ b.revision)
    (again stale : String) :
    let recreated := store (erase b) again
    save recreated tag stale = (412, recreated) := by
  have fresh : b.revision + 1 ≠ tag := by omega
  simp [save, commit, check, store, erase, fresh]

-- Resetting the counter reissues tag 1 and admits a stale save (ABA).
theorem resetOnDelete :
    let original := store ⟨0, none⟩ "draft"
    let deleted := { erase original with revision := 0 }
    let recreated := store deleted "again"
    save recreated 1 "stale" = (204, ⟨2, some (2, "stale")⟩) := by
  rfl

end TaskBoard
