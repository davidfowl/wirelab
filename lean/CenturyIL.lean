import DateGate
import CenturyBytes
namespace CenturyIL

-- Restricted symbolic execution. The two relative branches target the
-- second ldc.i4.s and add respectively. Only positive immediates are admitted.
def execute (code : List Nat) (year today suffix yy : Nat) : Option Nat :=
  do
    let op := code[3]?.getD 0
    let a := code[6]?.getD 0
    let b := code[10]?.getD 0
    guard (code = [2,4,3,op,4,31,a,43,2,31,b,88,37,5,89,31,100,93,89,42])
    guard (year ≤ 2147483647 ∧ today ≤ 9223372036854775807 ∧ suffix ≤ 9223372036854775807)
    guard (a < 128 ∧ b < 128 ∧ (op = 49 ∨ op = 50))
    let take := if op = 49 then decide (suffix ≤ today) else decide (suffix < today)
    let limit := year + if take then b else a
    guard (limit ≤ 2147483647 ∧ yy ≤ limit)
    -- dup, ldarg.3, sub, ldc.i4.s 100, rem, sub, ret
    let rem := (limit - yy) % 100
    guard (rem ≤ limit)
    return limit - rem


theorem exact (year today suffix yy : Nat) (lo : 1900 ≤ year) (hi : year ≤ 9999)
    (t : today < 10000000000) (s : suffix < 10000000000) (digits : yy < 100) :
    execute CenturyBytes.code year today suffix yy =
      some (DateGate.expand (DateGate.top year today suffix) yy) := by
  have t' : today ≤ 9223372036854775807 := by omega
  have s' : suffix ≤ 9223372036854775807 := by omega
  have h' : year ≤ 2147483647 := by omega
  by_cases h : suffix ≤ today
  · simp [execute, CenturyBytes.code, DateGate.expand, DateGate.top, h, guard, t', s', h',
          show year + 50 ≤ 2147483647 by omega,
          show yy ≤ year + 50 by omega,
          show (year + 50 - yy) % 100 ≤ year + 50 by omega]
  · simp [execute, CenturyBytes.code, DateGate.expand, DateGate.top, h, guard, t', s', h',
          show year + 49 ≤ 2147483647 by omega,
          show yy ≤ year + 49 by omega,
          show (year + 49 - yy) % 100 ≤ year + 49 by omega]
#print axioms exact
end CenturyIL
