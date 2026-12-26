import Std

namespace Transmit

-- Nanoseconds in a common monotonic domain. For a follow-up assume the
-- prior reply was verified before the attempt, sendall returned before the
-- post sample, and [lo, hi] brackets the matching software TX timestamp.
-- Neither sendall nor TX establishes peer receipt or a server decision.
def limit : Nat := 100000000

theorem checked (verified attempt lo hi post : Nat)
    (va : verified ≤ attempt) (al : attempt ≤ lo) (_lh : lo ≤ hi) (_ap : attempt ≤ post) :
    ∀ tx : Nat, lo ≤ tx → tx ≤ hi →
      tx - verified = (attempt - verified) + (tx - attempt) ∧
      lo - attempt ≤ tx - attempt ∧ tx - attempt ≤ hi - attempt ∧
      (verified + limit ≤ lo → limit ≤ tx - verified) ∧
      (attempt + limit ≤ lo → limit ≤ tx - attempt) ∧
      (hi + limit ≤ post → tx ≤ post ∧ limit ≤ post - tx) ∧
      (post < lo → post < tx) := by
  intro tx low high
  omega

-- One interval permits both orders, including a TX after the post sample.
-- Its lower endpoint alone would incorrectly certify a 100 ms post-TX gap.
theorem ambiguous :
    let lo := 30000000
    let hi := 130000001
    let post := 130000000
    lo < post ∧ post < hi ∧ lo + limit ≤ post ∧ ¬ hi + limit ≤ post := by
  decide

-- A single TCP stream starts at byte ID zero. Assume continuous, unwrapped
-- byte numbering and exactly this sequence of successful writes. Matching
-- an observed ID to the final byte does not guarantee a stamp per write.
-- The 37-byte GET begins with G. In split mode write zero appends another
-- G, later writes omit their first G, and only the final one omits the next G.
def size (split : Bool) (i : Nat) : Nat :=
  if split then if i = 0 then 38 else if i = 40 then 36 else 37 else 37

def written (split : Bool) : Nat → Nat
  | 0 => 0
  | i + 1 => written split i + size split i

def lastId (split : Bool) (i : Nat) : Nat :=
  if split && i < 40 then 37 * (i + 1) else 37 * (i + 1) - 1

theorem mapping (split : Bool) (i : Nat) (valid : i < 41) :
    written split (i + 1) = lastId split i + 1 ∧ lastId split i < 1517 ∧
    (split = true ∧ i < 40 → lastId split i / 37 = i + 1 ∧ lastId split i % 37 = 0) ∧
    (split = false ∨ i = 40 → lastId split i / 37 = i ∧ lastId split i % 37 = 36) := by
  have count : written split (i + 1) = lastId split i + 1 := by
    induction i with
    | zero => cases split <;> decide
    | succ i ih =>
      rw [written, ih (by omega)]
      cases split <;> simp [lastId, size] <;> (repeat' split) <;> omega
  refine ⟨count, ?_⟩
  cases split <;> simp [lastId] <;> (repeat' split) <;> omega

theorem injective (split : Bool) (i j : Nat) (same : lastId split i = lastId split j) :
    i = j := by
  unfold lastId at same
  repeat' split at same
  all_goals omega

theorem finalId : lastId false 40 = 1516 ∧ lastId true 40 = 1516 := by decide

#print axioms checked
#print axioms ambiguous
#print axioms mapping
#print axioms injective
#print axioms finalId
end Transmit

-- Candidate and decision bound the successful compare-exchange. The close
-- marker follows the server's successful Shutdown(Send). A client can have
-- started work on a write before the retirement that precedes its TX.
theorem Transmit.crossed (attempt candidate decision close lo : Nat)
    (a : attempt < candidate) (b : candidate ≤ decision)
    (c : decision ≤ close) (d : close < lo) :
    ∀ retire tx : Nat, candidate ≤ retire → retire ≤ decision → lo ≤ tx →
      attempt < retire ∧ retire < tx ∧ close < tx ∧ lo - close ≤ tx - close := by
  omega

#print axioms Transmit.crossed
