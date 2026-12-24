import RetryBytes
namespace RetryIL
open RetryBytes

-- Restricted unsigned ECMA-335 operations. Nat arguments represent uint32
-- inputs. bgt.un.s accepts forward short branches within the method.
def eval (a b : Nat) : Nat → List Nat → List Nat → Option Nat
  | 0, _, _ => none
  | _+1, 0x2a :: _, [x] => some x
  | n+1, 0x02 :: ops, stack => eval a b n ops (a :: stack)
  | n+1, 0x03 :: ops, stack => eval a b n ops (b :: stack)
  | n+1, 0xfe :: 0x05 :: ops, y :: x :: stack =>
      eval a b n ops ((if x < y then 1 else 0) :: stack)
  | n+1, 0x35 :: delta :: ops, y :: x :: stack =>
      if delta < 128 ∧ delta < ops.length then
        eval a b n (if x > y then ops.drop delta else ops) stack
      else none
  | _, _, _ => none

def isReplay (i bound : Nat) := eval i bound 8 IsReplay []
def preserve (bound issued : Nat) := eval bound issued 8 Preserve []

theorem check (i bound : Nat) :
    isReplay i bound = some (if i < bound then 1 else 0) := by rfl

theorem keep (bound issued : Nat) :
    preserve bound issued = some (max bound issued) := by
  change eval bound issued 5 (if issued > bound then [3,42] else [2,42,3,42]) [] = _
  split
  next h => rw [Nat.max_eq_right (by omega)]; rfl
  next h =>
    rw [Nat.max_eq_left (by omega)]
    rfl

-- The list contains the exclusive ends of abandoned windows in time order.
def remember (bound : Nat) : List Nat → Option Nat
  | [] => some bound
  | n :: ns => (preserve bound n).bind fun b => remember b ns

def blocked (i bound : Nat) (ends : List Nat) :=
  (remember bound ends).bind fun b => isReplay i b

theorem history (i bound : Nat) (ends : List Nat) :
    blocked i bound ends = some 1 ↔ i < bound ∨ ∃ n ∈ ends, i < n := by
  induction ends generalizing bound with
  | nil => simp [blocked,remember,check]
  | cons n ns ih =>
    unfold blocked
    rw [remember,keep]
    change blocked i (max bound n) ns = some 1 ↔ _
    rw [ih]
    simp [show i < max bound n ↔ i < bound ∨ i < n by omega,or_assoc]

theorem noThird (i old issued : Nat) (later : List Nat) (sent : i < issued) :
    blocked i old (issued :: later) = some 1 := by
  exact (history ..).mpr (.inr ⟨issued,by simp,sent⟩)

theorem fresh (i : Nat) (ends : List Nat) (unused : ∀ n ∈ ends, n ≤ i) :
    blocked i 0 ends = some 0 := by
  have aux (b : Nat) (le : b ≤ i) : blocked i b ends = some 0 := by
    induction ends generalizing b with
    | nil => simp [blocked,remember,check,Nat.not_lt.mpr le]
    | cons n ns ih =>
      unfold blocked
      rw [remember,keep]
      exact ih (fun k hk => unused k (by simp [hk])) _ (by have := unused n (by simp); omega)
  exact aux 0 (Nat.zero_le _)

#print axioms history
#print axioms noThird
#print axioms fresh
end RetryIL
