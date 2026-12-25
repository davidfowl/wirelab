import Std

namespace BusyProgress

-- #120. The active schedule moves the first byte of the next GET to the
-- previous write. This model describes intended writes, before transport.
variable (b : UInt8) (tail : List UInt8)

def ordinary (n : Nat) : List (List UInt8) :=
  List.replicate (n + 1) (b :: tail)

def active : Nat → List (List UInt8)
  | 0 => [b :: tail]
  | n + 1 => ((b :: tail) ++ [b]) :: (List.replicate n (tail ++ [b]) ++ [tail])

-- After k + 1 writes with more to come, the sent prefix has exactly
-- k + 1 whole GETs followed by the first byte of the next GET.
private theorem carry (n : Nat) :
    [b] ++ (List.replicate n (tail ++ [b])).flatten =
      (List.replicate n (b :: tail)).flatten ++ [b] := by
  induction n with
  | zero => simp
  | succ n ih =>
    simp only [List.replicate_succ, List.flatten_cons, List.append_assoc]
    rw [ih]
    simp

theorem nextByte (k rest : Nat) :
    ((active b tail (k + rest + 1)).take (k + 1)).flatten =
      (ordinary b tail k).flatten ++ [b] := by
  unfold ordinary
  rw [active, List.replicate_succ (n := k) (a := b :: tail)]
  simp only [List.take_succ_cons, List.flatten_cons, List.append_assoc]
  rw [List.take_append_of_le_length (by simp), List.take_replicate, Nat.min_eq_left (by omega)]
  rw [carry]

theorem sameBytes (n : Nat) :
    (active b tail n).flatten = (ordinary b tail n).flatten := by
  cases n with
  | zero => simp [active, ordinary]
  | succ n =>
    rw [active, ordinary, List.replicate_succ (n := n + 1)]
    simp only [List.flatten_cons, List.flatten_append,
               List.flatten_nil, List.append_nil, List.append_assoc]
    rw [← List.append_assoc [b], carry, List.replicate_succ']
    simp

-- Sending two whole messages also preserves the bytes. The first pause
-- then occurs without a prefix of the second message.
theorem wholeWrites (b : UInt8) (tail : List UInt8) :
    (ordinary b tail 1).flatten = (active b tail 1).flatten ∧
    ((ordinary b tail 1).take 1).flatten ≠ ((active b tail 1).take 1).flatten := by
  refine ⟨(sameBytes b tail 1).symm, ?_⟩
  intro h
  have sizes := congrArg List.length h
  simp [ordinary, active, List.replicate_succ] at sizes

#print axioms wholeWrites
#print axioms nextByte
#print axioms sameBytes
end BusyProgress
