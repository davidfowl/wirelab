import Std

namespace Duplex
-- Fault-free projection of Duplex.tla. The stop flag is derived from the
-- observed status. 1 denotes complete/reported and 2 short/failed.
structure State where
  sent : Nat
  taken : Nat
  reply : Nat
  seen : Nat
  content : Nat
  outcome : Nat
deriving Repr, DecidableEq

def initial : State := ⟨0,0,0,0,0,0⟩

def valid (size window : Nat) (s : State) : Prop :=
  s.taken ≤ s.sent ∧ s.sent ≤ size ∧ s.sent - s.taken ≤ window ∧
  (s.reply = 0 ∨ s.reply = 103 ∨ s.reply = 200 ∨ s.reply = 413) ∧
  (s.seen = 0 ∨ s.seen = 103 ∨ s.seen = s.reply) ∧ s.seen ≤ s.reply ∧
  (s.reply = 200 → s.taken = size) ∧
  (s.reply = 413 → 0 < s.taken ∧ s.taken < size) ∧
  (s.content = 0 ∨ (s.reply ≥ 200 ∧ s.content = 1) ∨ (s.reply = 413 ∧ s.content = 2)) ∧
  (s.outcome = 0 ∨ (s.seen ≥ 200 ∧ s.content ≠ 0 ∧ s.outcome = s.content))

inductive Action (n w : Nat) (s : State) : State → Prop where
  | write (active : s.seen ≠ 413) (left : s.sent < n) (room : s.sent-s.taken < w) :
      Action n w s {s with sent := s.sent+1}
  | read (left : s.taken < s.sent) (openPeer : s.reply ≠ 413) :
      Action n w s {s with taken := s.taken+1}
  | hint (now : s.reply = 0) : Action n w s {s with reply := 103}
  | refuse (now : s.reply < 200) (after : s.taken > 0) (early : s.taken < n) :
      Action n w s {s with reply := 413}
  | accept (now : s.reply < 200) (all : s.taken = n) :
      Action n w s {s with reply := 200}
  | observe (fresh : s.reply ≠ s.seen) : Action n w s {s with seen := s.reply}
  | supply (ready : s.reply = 200 ∨ s.seen = 413 ∨ (s.reply = 413 ∧ s.sent = n))
      (empty : s.content = 0) (k : Nat) (kind : k = 1 ∨ (s.reply = 413 ∧ k = 2)) :
      Action n w s {s with content := k}
  | publish (final : s.seen ≥ 200) (available : s.content ≠ 0) :
      Action n w s {s with outcome := s.content}

def step (n w : Nat) (s t : State) := s.outcome = 0 ∧ Action n w s t

-- Each work event strictly increases a bounded sum, independently of
-- the order in which the transport and the two endpoints run.
def score (s : State) := s.sent+s.taken+s.reply+s.seen+s.content+s.outcome

theorem start (n w : Nat) : valid n w initial := by simp [valid,initial]

set_option maxHeartbeats 2000000

theorem preserve {n w : Nat} {s t : State} (v : valid n w s) (h : step n w s t) :
    valid n w t ∧ score s < score t := by
  rcases h with ⟨pending,a⟩
  cases a <;> simp [valid,score] at * <;> omega

theorem enabled {n w : Nat} {s : State} (v : valid n w s) (capacity : 0 < w)
    (pending : s.outcome = 0) : ∃ t, step n w s t := by
  unfold valid at v
  by_cases fresh : s.reply ≠ s.seen
  · exact ⟨_,pending,.observe fresh⟩
  by_cases final : s.reply ≥ 200
  · by_cases more : s.content = 0
    · exact ⟨_,pending,.supply (by omega) more 1 (.inl rfl)⟩
    · exact ⟨_,pending,.publish (by omega) more⟩
  by_cases all : s.taken = n
  · exact ⟨_,pending,.accept (by omega) all⟩
  by_cases queued : s.taken < s.sent
  · exact ⟨_,pending,.read queued (by omega)⟩
  exact ⟨_,pending,.write (by omega) (by omega) (by omega)⟩

theorem terminate {n w : Nat} (trace : Nat → State)
    (first : trace 0 = initial)
    (work : ∀ i, (trace i).outcome = 0 → step n w (trace i) (trace (i+1))) :
    ∃ i, i ≤ 2*n+830 ∧ (trace i).outcome ≠ 0 := by
  apply Classical.byContradiction
  intro never
  have pending (i : Nat) (le : i ≤ 2*n+830) : (trace i).outcome = 0 :=
    by exact Classical.byContradiction (fun h => never ⟨i,le,h⟩)
  have grow (i : Nat) (le : i ≤ 2*n+830) :
      valid n w (trace i) ∧ i ≤ score (trace i) := by
    induction i with
    | zero => rw [first]; exact ⟨start ..,by simp⟩
    | succ i ih =>
      obtain ⟨v,g⟩ := ih (by omega)
      obtain ⟨next,inc⟩ := preserve v (work i (pending i (by omega)))
      exact ⟨next,by omega⟩
  obtain ⟨v,g⟩ := grow (2*n+830) (by omega)
  have zero := pending (2*n+830) (by omega)
  simp only [valid,score] at v g
  omega

-- The serial sender's only option on an unread 413 is to write until
-- completion. With no remaining window and bytes left it cannot do so.
theorem serialStall (n w taken : Nat) (sent : Nat) (gap : sent = taken+w)
    (left : sent < n) (nonzero : 0 < taken) :
    let s : State := ⟨sent,taken,413,0,0,0⟩
    valid n w s ∧ ∀ t, step n w s t → t.seen = 413 := by
  dsimp
  constructor
  · simp [valid]; omega
  · rintro t ⟨_,a⟩
    cases a <;> simp_all <;> omega

theorem noMoreWrites {n w : Nat} {s t : State}
    (v : valid n w s) (seen : s.seen = 413) (h : step n w s t) :
    t.sent = s.sent ∧ t.seen = 413 := by
  rcases h with ⟨_,a⟩
  cases a <;> simp [valid,seen] at * <;> omega

#print axioms noMoreWrites
#print axioms preserve
#print axioms enabled
#print axioms terminate
#print axioms serialStall
end Duplex
