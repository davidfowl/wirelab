import Std

namespace Lanes

-- A released wave. Each sender moves through a fixed list of sockets.
-- It cannot start another write until it has checked the previous reply.
-- Only the ordered finish stamps on one client clock are needed here.
def late (d : Nat) (ends : List Nat) := ends.filter (d < ·)

-- Count successors whose immediate predecessor is still unfinished.
-- The final request has no successor, even when it finishes late.
def behind (d : Nat) : List Nat → Nat
  | [] | [_] => 0
  | a :: b :: xs => (if d < a then 1 else 0) + behind d (b :: xs)

theorem serial (d : Nat) (ends : List Nat) (ordered : ends.Pairwise (· ≤ ·)) :
    behind d ends = (late d ends).length - 1 := by
  induction ends with
  | nil => rfl
  | cons a xs ih =>
    cases xs with
    | nil => simp [behind, late, List.filter]; split <;> rfl
    | cons b xs =>
      obtain ⟨h, rest⟩ := List.pairwise_cons.mp ordered
      have ab : a ≤ b := h b (by simp)
      rw [behind, ih rest]
      by_cases ha : d < a
      · have hb : d < b := by omega
        simp [late, List.filter, ha, hb]
        omega
      · simp [late, List.filter, ha]

-- Aggregate the unfinished counts across arbitrary senders. Each nonempty
-- unfinished suffix contributes one head and the rest are behind that head.
def heads (xs : List Nat) := (xs.filter (0 < ·)).length

theorem bounds (cap : Nat) (xs : List Nat) (fit : ∀ x ∈ xs, x ≤ cap) :
    xs.sum = heads xs + (xs.map (· - 1)).sum ∧
    heads xs ≤ xs.length ∧ xs.sum ≤ heads xs * cap := by
  induction xs with
  | nil => simp [heads]
  | cons x xs ih =>
    have bound := fit x (by simp)
    obtain ⟨total, count, capacity⟩ := ih (fun y hy => fit y (by simp [hy]))
    cases x with
    | zero =>
      have zero : heads (0 :: xs) = heads xs := by simp [heads, List.filter]
      simp only [zero, List.sum_cons, List.map_cons, List.length_cons]
      omega
    | succ n =>
      have more : heads ((n + 1) :: xs) = heads xs + 1 := by simp [heads, List.filter]
      simp only [more, List.sum_cons, List.map_cons, List.length_cons, Nat.add_mul, Nat.one_mul]
      omega

#guard behind 50 [12, 50, 51, 52, 70] == 2
#guard behind 50 [51] == 0

end Lanes
