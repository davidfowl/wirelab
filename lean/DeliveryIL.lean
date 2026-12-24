import ReturnedRange
import DeliveryBytes

namespace DeliveryIL
open ByteRanges DeliveryBytes

-- The parsed operands and successfully observed stage length are nonnegative.
-- This bound admits the parser's sentinel (limit + 1). BodyBuffer.Length is Int64.
def cap := 16777216

structure Input where
  lo : Nat
  hi : Nat
  first : Nat
  last : Nat
  size : Nat
  total : Option Nat
  multipart : Bool

def domain (x : Input) : Prop :=
  x.lo ≤ cap ∧ x.hi ≤ cap ∧ x.first ≤ cap+1 ∧ x.last ≤ cap+1 ∧ x.size ≤ cap

def bound (n : Option Nat) := min (cap+1) (n.getD (cap+1))

-- Exact instruction templates. The relative branches in Fits target the
-- shared ldc.i4.0; ret at PC 32. The fallthrough executes clt; ret.
-- Keep the immediate, branch polarity and Emit operands symbolic.
def checkShape (k : Nat) : List Nat :=
  [14,6,45,28, 2,4,48,24, 4,5,48,20, 5,3,48,16,
   5,4,89,k,88,106,14,4,51,6, 5,14,5,254,4,42, 22,42]

-- Closed-world symbolic execution of the caller. Stream.get_Length,
-- Fits, InvalidDataException::.ctor and Emit tokens resolve in the DLL.
-- The success branch at PC 21 skips newobj; throw and reaches PC 29.
def callerShape (branch left right : Nat) : List Nat :=
  [4,5,14,4,14,5,3,111] ++ lengthToken ++
  [14,6,14,7,40] ++ fitsToken ++ [branch,6,115] ++ errorToken ++
  [122,2,3,32,206,0,0,0,14,left,14,right,14,8,40] ++ emitToken ++ [42]

structure Program where
  inc : Nat
  onTrue : Bool
  left : Nat
  right : Nat
  deriving DecidableEq

def decode (test code : List Nat) : Option Program := do
  let k ← test[19]?
  let branch ← code[21]?
  let left ← code[37]?
  let right ← code[39]?
  guard (test = checkShape k ∧ code = callerShape branch left right)
  guard (22 ≤ k ∧ k ≤ 30 ∧ (branch = 44 ∨ branch = 45))
  guard ((left = 4 ∨ left = 5) ∧ (right = 4 ∨ right = 5))
  return ⟨k-22, branch == 45, left, right⟩

inductive Action
  | refuse
  | emit (status first last : Nat)
  deriving DecidableEq

def evaluate (p : Program) (x : Input) : Action :=
  let fits := !x.multipart && decide (x.lo ≤ x.first) && decide (x.first ≤ x.last) &&
    decide (x.last ≤ x.hi) && decide (x.last - x.first + p.inc = x.size) &&
    decide (x.last < bound x.total)
  let arg := fun i => if i = 4 then x.first else x.last
  if fits = p.onTrue then .emit 206 (arg p.left) (arg p.right) else .refuse

-- The sub, add and conv.i8 occur only on the ordered path.
theorem arithmetic (x : Input) (h : domain x) (ord : x.first ≤ x.last)
    (inc : Nat) (small : inc ≤ 8) :
    (x.last : Int) - x.first + inc = ((x.last - x.first + inc : Nat) : Int) ∧
    x.last - x.first + inc < 2147483648 ∧ bound x.total < 2147483648 ∧
    x.size < 9223372036854775808 := by
  unfold domain cap at h
  unfold bound cap
  omega

def run (x : Input) := (decode check caller).map (fun p => evaluate p x)

theorem decoded : decode check caller = some ⟨1,true,4,5⟩ := by decide

theorem compiled (x : Input) (h : domain x) :
    run x = some (.emit 206 x.first x.last) ↔
      x.multipart = false ∧ delivery x.lo x.hi x.first x.last x.size x.total := by
  rw [← delivered]
  have lim := h.2.1
  simp only [run,decoded,Option.map_some,evaluate]
  cases e : x.total <;> cases m : x.multipart <;>
    simp [e,m,bound,accept] <;> intros <;> omega

theorem failure (x : Input) (h : domain x) :
    run x = some .refuse ↔
      ¬ (x.multipart = false ∧ delivery x.lo x.hi x.first x.last x.size x.total) := by
  rw [← compiled x h]
  simp [run,decoded,evaluate]

-- Compose the server's independent closed-range model with the client.
-- No bound on the representation length is needed. Only the delivered
-- slice and the requested positions must fit the local budgets.
theorem fromSlice (data : List UInt8) (a b : Nat) (ok : a ≤ b) (hit : a < data.length)
    (offset : b ≤ cap) (payload : (slice data (.closed a b)).length ≤ cap) :
    let p := bounds data.length (.closed a b)
    run ⟨a,b,p.1,p.2-1,(slice data (.closed a b)).length,some data.length,false⟩ =
      some (.emit 206 p.1 (p.2-1)) := by
  let p := bounds data.length (.closed a b)
  let x : Input := ⟨a,b,p.1,p.2-1,(slice data (.closed a b)).length,some data.length,false⟩
  have h : domain x := by
    simp only [domain,x,p,bounds]
    omega
  exact (compiled x h).mpr ⟨rfl,(delivered _ _ _ _ _ _).mp (roundTrip data a b ok hit)⟩

#print axioms arithmetic
#print axioms fromSlice
#print axioms decoded
#print axioms compiled
#print axioms failure
end DeliveryIL
