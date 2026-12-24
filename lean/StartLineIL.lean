import StartLine
import Selector
import StatusBytes
import VersionBytes

namespace StartLineIL
open StartLine
set_option maxRecDepth 4096

theorem observed : VersionBytes.cells = cells := by rfl

theorem lookup (a b : Nat) (ha : a < 10) (hb : b < 10) :
    Selector.execute VersionBytes.code VersionBytes.token VersionBytes.cells a b 0 =
      some (version a b) := by
  change (if 10*a < 2147483648 then
    if b+10*a < 2147483648 then VersionBytes.cells[b+10*a]? else none else none) = _
  rw [observed,if_pos (by omega),if_pos (by omega)]
  simp [cells,List.getElem?_range,show b+10*a<100 by omega,
    show (b+10*a)/10=a by omega,show (b+10*a)%10=b by omega]

-- Only straight-line, nonnegative int32 operations. No implicit array reference.
def runDigits (a b c : Nat) : List Nat → List Nat → Option Nat
  | 2 :: ops, s => runDigits a b c ops (a :: s)
  | 3 :: ops, s => runDigits a b c ops (b :: s)
  | 4 :: ops, s => runDigits a b c ops (c :: s)
  | 31 :: k :: ops, s => if k < 128 then runDigits a b c ops (k :: s) else none
  | 90 :: ops, x :: y :: s =>
    if x*y < 2147483648 then runDigits a b c ops ((x*y) :: s) else none
  | 88 :: ops, x :: y :: s =>
    if x+y < 2147483648 then runDigits a b c ops ((x+y) :: s) else none
  | [42], [n] => some n
  | _, _ => none

theorem correct (a b c : Nat) (ha : a<10) (hb : b<10) (hc : c<10) :
    runDigits a b c StatusBytes.code [] = some (combine a b c) := by
  simp only [StatusBytes.code,runDigits,combine]
  repeat' split
  all_goals first | omega | (congr 1; omega)

def compiled (a b c : Nat) := (runDigits a b c StatusBytes.code []).getD 0

theorem exact (src reason : List Nat) (n : Nat) :
    parse compiled src = some (n,reason) ↔ grammar src n reason := by
  rw [← StartLine.exact]
  unfold parse
  split
  next a b c rest =>
    split
    · rw [compiled,correct _ _ _ (by omega) (by omega) (by omega)]
      rfl
    · rfl
  next => rfl

#print axioms lookup
#print axioms exact
end StartLineIL
