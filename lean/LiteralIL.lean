import EmitLiteral
import Selector
import LiteralBytes

namespace LiteralIL
open Literal State
set_option maxRecDepth 16384
set_option maxHeartbeats 4000000

theorem observed : LiteralBytes.cells = cells := by rfl

def lookup (s : State) (b : Nat) :=
  Selector.execute LiteralBytes.code LiteralBytes.token LiteralBytes.cells (index s) b 0

theorem compiled (s : State) (b : Nat) (ascii : b < 128) :
    lookup s b = some (index (step s b)) := by
  have bound : index s < 6 := by cases s <;> decide
  change (if 128 * index s < 2147483648 then
    if b + 128 * index s < 2147483648 then
      LiteralBytes.cells[b + 128 * index s]? else none else none) = _
  rw [if_pos (by omega),if_pos (by omega),observed,Nat.add_comm,Nat.mul_comm]
  exact entry s b ascii

def read (s : State) (b : Nat) := (lookup s b >>= fun i => states[i]?).getD dead

theorem fold (s : State) (xs : List Nat) (ascii : ∀ b ∈ xs, b < 128) :
    xs.foldl read s = run s xs := by
  induction xs generalizing s with
  | nil => rfl
  | cons b bs ih =>
    have h : read s b = step s b := by
      simp [read,compiled s b (ascii b (by simp)),inverse]
    rw [List.foldl_cons,h,ih _ (fun x hx => ascii x (by simp [hx]))]
    rfl

theorem accepts (xs : List Nat) (ascii : ∀ b ∈ xs, b < 128) :
    xs.foldl read start = body ↔ grammar xs := by
  rw [fold start xs ascii,exactSyntax]

#print axioms observed
#print axioms compiled
#print axioms accepts
end LiteralIL
