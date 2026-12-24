import ByteRanges
namespace ByteRanges

-- A single closed request, and a decoded single-part 206.
-- The wire positions are inclusive. Size counts delivered octets.
def accept (a b first last size : Nat) (total : Option Nat) : Prop :=
  a ≤ first ∧ first ≤ last ∧ last ≤ b ∧ size = last-first+1 ∧
  ∀ n, total = some n → last < n

-- An independent contract using the mapping from payload offsets.
def delivery (a b first last size : Nat) (total : Option Nat) : Prop :=
  size > 0 ∧ first + size = last + 1 ∧
  ∀ i, i < size → a ≤ first+i ∧ first+i ≤ b ∧ (∀ n, total = some n → first+i < n)

theorem delivered (a b first last size : Nat) (total : Option Nat) :
    accept a b first last size total ↔ delivery a b first last size total := by
  constructor
  · rintro ⟨lo,ord,hi,len,full⟩
    refine ⟨by omega, by omega, ?_⟩
    intro i h
    refine ⟨by omega,by omega,?_⟩
    intro n hn
    have := full n hn
    omega
  · rintro ⟨pos,h,all⟩
    have start := all 0 (by omega)
    have stop := all (size-1) (by omega)
    refine ⟨by omega,by omega,by omega,by omega,?_⟩
    intro n hn
    have := stop.2.2 n hn
    omega

theorem roundTrip (data : List UInt8) (a b : Nat) (ok : a ≤ b) (hit : a < data.length) :
    let r := Request.closed a b
    let p := bounds data.length r
    accept a b p.1 (p.2-1) (slice data r).length (some data.length) := by
  dsimp only
  rw [length data (.closed a b) ok]
  simp only [accept,bounds,Option.some.injEq]
  refine ⟨by omega,by omega,by omega,by omega,?_⟩
  intro n hn
  omega

-- The received total might contain arbitrarily many digits.
theorem capTotal (last n cap : Nat) (h : last ≤ cap) :
    last < min (cap+1) n ↔ last < n := by omega

#print axioms delivered
#print axioms roundTrip
#print axioms capTotal
end ByteRanges
