import ClientBoundary

namespace ReadEnd
open ClientBoundary Outstanding

-- The scripted peer offers a valid prefix and then one of two distinct
-- transport results. Only an actual read can observe that result.
inductive Ending where
  | fin | error
  deriving DecidableEq, Repr

def needsRead (m : Mode) (h f : Nat) (reads : List Nat) : Bool :=
  m == .eof || remaining (h + f) reads != 0

def result (m : Mode) (h f : Nat) (reads : List Nat) (next : Ending) : Event :=
  if needsRead m h f reads && next == .error then .fault
  else classify m h f (reads.sum - (h + f)) reads

theorem observes (m : Mode) (h f : Nat) (reads : List Nat) :
    needsRead m h f reads = true ↔ m = .eof ∨ reads.sum < h + f := by
  cases m <;> simp [needsRead, segmented] <;> omega

-- RFC 9112 §§6.3 and 8. The end signal matters for close delimitation.
-- A later queued error cannot retract a self-delimited reply.
theorem publication (m : Mode) (h f : Nat) (reads : List Nat) (next : Ending) :
    (run [1] [result m h f reads next]).delivered = [1] ↔
      h ≤ reads.sum ∧ (if m = .eof then next = .fin else h + f ≤ reads.sum) := by
  unfold result
  split
  · rename_i blocked
    rw [Bool.and_eq_true, observes, beq_iff_eq] at blocked
    rcases blocked with ⟨incomplete, rfl⟩
    cases m <;> simp [run] at * <;> omega
  · rename_i complete
    rw [Bool.and_eq_true, observes, beq_iff_eq] at complete
    rw [delivery]
    cases m <;> cases next <;> simp [Complete] at * <;> omega

theorem ready (m : Mode) (h f : Nat) (reads : List Nat) (next : Ending) :
    ClientReuse.CanSend 1 [result m h f reads next] ↔
      m = .persistent ∧ reads.sum = h + f := by
  unfold result
  split
  · rename_i blocked
    rw [Bool.and_eq_true, observes, beq_iff_eq] at blocked
    cases m <;> simp [ClientReuse.CanSend, run] at * <;> omega
  · rw [reuse]
    cases m <;> simp <;> omega

-- After a complete close-delimited head the same body prefix distinguishes
-- these observers, even at zero content bytes.
theorem distinguish (h f : Nat) (reads : List Nat) (head : h ≤ reads.sum) :
    result .eof h f reads .fin = .peerClose ∧
    result .eof h f reads .error = .fault := by
  simp [result, needsRead, classify, needed, segmented, Nat.sub_eq_zero_of_le head]

#print axioms observes
#print axioms publication
#print axioms ready
#print axioms distinguish
end ReadEnd
