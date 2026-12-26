-- First scripted accept only. Registration owns n distinct slots. Each
-- slot has attempted, is queued locally, still needs external publication
-- or has lost its permission. These categories must partition the slots.
structure Slots where
  attempts : Nat
  ready : Nat
  pending : Nat
  lost : Nat

def Slots.total (s : Slots) := s.attempts + s.ready + s.pending + s.lost

def Slots.post (s : Slots) := {s with ready := s.ready + 1, pending := s.pending - 1}
def Slots.run (s : Slots) := {s with ready := s.ready - 1, attempts := s.attempts + 1}

theorem post_owns (s : Slots) (h : 0 < s.pending) : s.post.total = s.total := by
  simp [Slots.post, Slots.total]
  omega

theorem run_owns (s : Slots) (h : 0 < s.ready) : s.run.total = s.total := by
  simp [Slots.run, Slots.total]
  omega

theorem drain (s : Slots) (empty : s.ready = 0) :
    s.attempts = s.total ↔ s.pending = 0 ∧ s.lost = 0 := by
  unfold Slots.total
  omega

-- Replay checks unique slot membership separately. The later count
-- only partitions observations. A missing attempt at that later cut
-- does not imply permanent loss without assumptions on future steps.
def counts (slots first last : Nat) : Slots :=
  ⟨first, 0, last - first, slots - last⟩

theorem cuts (slots first last : Nat) (a : first ≤ last) (b : last ≤ slots) :
    (counts slots first last).total = slots := by
  simp [counts, Slots.total]
  omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let [slots, first, last] := (arg.splitOn ",").map String.toNat!
      | throw (IO.userError "invalid launch")
    if first > last || last > slots then throw (IO.userError "invalid attempts")
    let s := counts slots first last
    IO.println s!"{s.total} {s.pending} {s.lost}"
