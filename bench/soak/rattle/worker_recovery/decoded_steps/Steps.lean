import Std

namespace Steps

def target (n : Nat) : Nat :=
  if n > 2097152 then 4194304
  else if n > 1114112 then 2228224
  else if n > 589824 then 1179648
  else if n > 327680 then 655360
  else if n > 196608 then 393216
  else if n > 131072 then 262144
  else 0

-- Positive decoded reads only. This bounds the requested reservation,
-- not the allocator, an earlier allocation or the memory of a process.
theorem earned (n : Nat) (admitted : n ≤ 4194304) :
    target n = 0 ∨ (n ≤ target n ∧ target n ≤ 4194304 ∧ target n ≤ 2 * n - 1) := by
  unfold target
  repeat' first | omega | split

-- Once the first step is earned even the longest next direct offer
-- fits. The final remaining offer cannot exceed the decoded limit.
theorem offer (n window : Nat) (first : 131072 < n) (bounded : window ≤ 65536)
    (fits : n + window ≤ 4194304) : n + window ≤ target n := by
  unfold target
  repeat' first | omega | split

end Steps

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [k,n,cap] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected chunked,length,capacity")
    let t := if k == 1 then Steps.target n else 0
    unless k ≤ 1 && n ≤ 4194304 && cap ≥ n && (t == 0 || cap == t) do
      throw (IO.userError "native vector differs from decoded target")
    let ceiling := if n == 0 then 0 else max 8 (2*n-1)
    IO.println s!"{t} {decide (cap > ceiling)}"
