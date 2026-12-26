import Std

namespace Refund

-- Reservation::drop in src/rattle/src/lib.rs returns credit with fetch_add.
-- List order is that atomic's modification order, independent of worker IDs.
-- Assume a single wave, one refund per grant, no intervening takes or other
-- updates, and capacity fitting usize. Uniform charge and decoded body length
-- are separate inputs. The experimental guard uses limit = 4194304.
def candidates (prior capacity charge body limit : Nat) : List Nat → List Nat
  | [] => []
  | worker :: rest =>
    let after := prior + charge
    let more := candidates after capacity charge body limit rest
    if prior + charge = capacity ∧ body = limit then worker :: more else more

-- Every earlier addition stays strictly below capacity. At the last refund
-- the balance test succeeds, leaving only the length test.
private theorem finalRefund (earlier : List Nat) (last prior capacity charge body limit : Nat)
    (positive : 0 < charge) (balance : prior + (earlier ++ [last]).length * charge = capacity) :
    candidates prior capacity charge body limit (earlier ++ [last]) =
      if body = limit then [last] else [] := by
  induction earlier generalizing prior with
  | nil =>
    change prior + 1 * charge = capacity at balance
    rw [Nat.one_mul] at balance
    change (if prior + charge = capacity ∧ body = limit then [last] else []) = _
    by_cases h : body = limit
    · rw [if_pos ⟨balance, h⟩, if_pos h]
    · rw [if_neg (fun p => h p.2), if_neg h]
  | cons worker rest ih =>
    rw [List.cons_append, List.length_cons, Nat.succ_mul, ← Nat.add_assoc,
      Nat.add_right_comm] at balance
    have live : 0 < (rest ++ [last]).length := by
      cases rest <;> exact Nat.succ_pos _
    have below : prior + charge < capacity := by
      rw [← balance]
      exact Nat.lt_add_of_pos_right (Nat.mul_pos live positive)
    rw [List.cons_append, candidates, if_neg (fun h => Nat.ne_of_lt below h.1)]
    exact ih (prior + charge) balance

theorem wave (order : List Nat) (live : order ≠ []) (charge body limit : Nat)
    (positive : 0 < charge) :
    candidates 0 (order.length * charge) charge body limit order =
      if body = limit then [order.getLast live] else [] := by
  have split := List.dropLast_concat_getLast live
  have h := finalRefund order.dropLast (order.getLast live) 0 (order.length * charge)
    charge body limit positive (by rw [Nat.zero_add, split])
  rwa [split] at h

-- With all bodies full the guard reduces to the capacity test alone.
theorem full (order : List Nat) (live : order ≠ []) (charge limit : Nat)
    (positive : 0 < charge) :
    candidates 0 (order.length * charge) charge limit limit order = [order.getLast live] := by
  rw [wave order live charge limit limit positive, if_pos rfl]

theorem oneByte (order : List Nat) (live : order ≠ []) (charge limit : Nat)
    (positive : 0 < charge) (larger : 1 < limit) :
    candidates 0 (order.length * charge) charge 1 limit order = [] := by
  rw [wave order live charge 1 limit positive, if_neg (Nat.ne_of_lt larger)]

end Refund

def main (args : List String) : IO Unit := do
  let [some slots, some charge, some body, some limit] := args.map String.toNat?
    | throw (IO.userError "expected SLOTS CHARGE BODY LIMIT")
  if slots = 0 ∨ charge = 0 then
    throw (IO.userError "slots and charge must be positive")
  let capacity := slots * charge
  let selected := Refund.candidates 0 capacity charge body limit (List.range slots)
  IO.println s!"{capacity} {selected.length}"
