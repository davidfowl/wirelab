import ChainSpec
import CodingIL
import FramingBridge

namespace ChainBridge
open Codings

def flag : Token → Bool
  | .chunk => true
  | .other => false

def conforms (f : Nat → Bool → Nat) : Prop :=
  ∀ s t, chainSpec (index s) (flag t) (f (index s) (flag t))

theorem meaning (s : State) (t : Token) (n : Nat) :
    chainSpec (index s) (flag t) n ↔ n = index (step s t) := by
  cases s <;> cases t <;> simp [chainSpec,flag,index,step]

def run (f : Nat → Bool → Nat) (q : Nat) (tokens : List Token) :=
  tokens.foldl (fun n t => f n (flag t)) q

theorem simulate (f) (contract : conforms f) (s : State) (tokens : List Token) :
    run f (index s) tokens = index (scan s tokens) := by
  induction tokens generalizing s with
  | nil => rfl
  | cons t ts ih =>
    change run f (f (index s) (flag t)) ts = index (scan (step s t) ts)
    rw [(meaning s t _).mp (contract s t),ih]

def fieldsRun (f : Nat → Bool → Nat) (ls : List (List Token)) :=
  ls.foldl (run f) 0

theorem preserve (f) (contract : conforms f) (ls : List (List Token)) :
    fieldsRun f ls = index (fields ls) := by
  have lift (s : State) (xs : List (List Token)) :
      xs.foldl (run f) (index s) = index (xs.foldl scan s) := by
    induction xs generalizing s with
    | nil => rfl
    | cons ts rest ih => rw [List.foldl_cons,List.foldl_cons,simulate f contract,ih]
  exact lift .start ls

theorem agreement (f) (contract : conforms f) (ls : List (List Token)) :
    CodingIL.run 0 ls.flatten = some (fieldsRun f ls) := by
  rw [CodingIL.compiledSpec,preserve f contract,ordered]

def coding : Nat → Wire.Transfer
  | 0 => .absent
  | 1 | 3 => .other
  | 2 => .chunked
  | _ => .invalid

theorem finish (s : State) : coding (index s) = transfer s := by cases s <;> rfl

theorem request (f) (contract : conforms f) (ls : List (List Token)) :
    FramingBridge.permits .request (coding (fieldsRun f ls)) .absent 2 ↔
    ls.flatten.count .chunk = 1 ∧ ls.flatten.getLast? = some .chunk := by
  rw [preserve f contract,finish,FramingBridge.meaning,← requestBoundary]
  cases transfer (fields ls) <;> decide

theorem duplicate (f) (contract : conforms f) (ls : List (List Token))
    (many : ls.flatten.count .chunk ≥ 2) (cl : Wire.Length) (n : Nat) :
    FramingBridge.permits .request (coding (fieldsRun f ls)) cl n ↔ n = 5 := by
  rw [preserve f contract,finish,FramingBridge.meaning,duplicateReject ls many]; rfl

#print axioms meaning
#print axioms agreement
#print axioms request
#print axioms duplicate
end ChainBridge
