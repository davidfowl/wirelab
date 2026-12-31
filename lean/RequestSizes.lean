import SizeBytes

/- RFC 9112 §7.1 and the private origin's stricter rule from #74.
   The request guard runs before interpreting a size, including zero.
   This says nothing about numeric overflow, trailers or the client. -/
namespace RequestSizes

abbrev Octet := Fin 256

def hex (b : Octet) : Prop :=
  (48 ≤ b.val ∧ b.val ≤ 57) ∨ (65 ≤ b.val ∧ b.val ≤ 70) ∨ (97 ≤ b.val ∧ b.val ≤ 102)

-- The inspector resolved the call to System.Char and evaluated all bytes.
set_option maxRecDepth 4096 in
set_option maxHeartbeats 4000000 in
theorem digits : ∀ b : Octet, b.val ∈ SizeBytes.digits ↔ hex b := by
  unfold hex
  decide +kernel

theorem counters : SizeBytes.start = 0 ∧ SizeBytes.step = 1 := by decide

-- Successful paths from the loop test to the call, indexed by the
-- span offset. The IL extractor checks the entry and both branch targets.
inductive Reaches (s : List Octet) : Nat → Prop
  | done (i) (endOfSpan : s.length ≤ i) : Reaches s i
  | next (i) (inSpan : i < s.length)
      (digit : s[i].val ∈ SizeBytes.digits)
      (more : Reaches s (i + SizeBytes.step)) : Reaches s i

-- An increment occurs only in the loop body. Signed addition stays exact.
theorem increment (n i : Nat) (span : n ≤ 2147483647) (inSpan : i < n) :
    i + SizeBytes.step ≤ 2147483647 := by
  rw [counters.2]
  omega

theorem suffix (s : List Octet) (i : Nat) :
    Reaches s i ↔ ∀ j, i ≤ j → (h : j < s.length) → hex s[j] := by
  constructor
  · intro path
    induction path with
    | done i stop => intro j low high; omega
    | next i pos d _ ih =>
      intro j low high
      by_cases eq : i = j
      · subst j; exact (digits _).mp d
      · exact ih j (by rw [counters.2]; omega) high
  · intro all
    by_cases pos : i < s.length
    · apply Reaches.next i pos ((digits _).mpr (all i (Nat.le_refl i) pos))
      apply (suffix s (i + SizeBytes.step)).mpr
      intro j low high
      exact all j (by omega) high
    · exact Reaches.done i (by omega)
termination_by s.length - i
decreasing_by rw [counters.2]; omega

-- Chunk's first branch throws on the empty span. Crossing this guard is
-- necessary, not sufficient, for the subsequent numeric parser to succeed.
def guarded (s : List Octet) := Reaches s SizeBytes.start ∧ s ≠ []

theorem requestLine (s : List Octet) :
    guarded s ↔ s ≠ [] ∧ ∀ b ∈ s, hex b := by
  rw [guarded, counters.1, suffix, and_comm]
  simp only [Nat.zero_le, true_implies]
  constructor
  · rintro ⟨ne, h⟩
    refine ⟨ne, ?_⟩
    intro b hb
    obtain ⟨i, hi, rfl⟩ := List.mem_iff_getElem.mp hb
    exact h i hi
  · rintro ⟨ne, h⟩
    exact ⟨ne, fun _ _ => h _ (List.getElem_mem _)⟩

#print axioms digits
#print axioms counters
#print axioms increment
#print axioms requestLine
end RequestSizes
