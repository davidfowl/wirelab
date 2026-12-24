import Policy

namespace Selector
-- Restricted ECMA-335 stack semantics. The sole array reference is loaded
-- before any integers and remains below them until the final ldelem.i4.
def eval (table : List Nat) (r t l : Nat) : List Nat → List Nat → Option Nat
  | 0x02 :: ops, stack => eval table r t l ops (r :: stack)
  | 0x03 :: ops, stack => eval table r t l ops (t :: stack)
  | 0x04 :: ops, stack => eval table r t l ops (l :: stack)
  | 0x18 :: ops, stack => eval table r t l ops (2 :: stack)
  | 0x19 :: ops, stack => eval table r t l ops (3 :: stack)
  | 0x1b :: ops, stack => eval table r t l ops (5 :: stack)
  | 0x20 :: 128 :: 0 :: 0 :: 0 :: ops, stack => eval table r t l ops (128 :: stack)
  | 0x1f :: k :: ops, stack =>
    if k < 128 then eval table r t l ops (k :: stack) else none
  | 0x5a :: ops, a :: b :: stack =>
    if a*b < 2147483648 then eval table r t l ops ((a*b) :: stack) else none
  | 0x58 :: ops, a :: b :: stack =>
    if a+b < 2147483648 then eval table r t l ops ((a+b) :: stack) else none
  | [0x94,0x2a], [i] => table[i]?
  | _, _ => none

def execute (code token table : List Nat) (r t l : Nat) : Option Nat :=
  match code with
  | 0x7e :: a :: b :: c :: d :: ops =>
    if [a,b,c,d] == token then eval table r t l ops [] else none
  | _ => none

def role : Wire.Role → Nat
  | .request => 0 | .response => 1 | .noBody => 2 | .handoff => 3
def transfer : Wire.Transfer → Nat
  | .absent => 0 | .chunked => 1 | .other => 2 | .invalid => 3
def length : Wire.Length → Nat
  | .absent => 0 | .valid => 1 | .invalid => 2
def mode : Wire.Mode → Nat
  | .empty => 0 | .fixed => 1 | .chunks => 2 | .eof => 3 | .switch => 4 | .reject => 5
end Selector
