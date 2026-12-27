import Std

/- The modeled initial reserve sets an exact vector capacity. The
   allocator's virtual room and RSS are separate observations. -/
def ask (total used cap : Nat) : Nat :=
  if 262144 ≤ total ∧ total ≤ 4194304 ∧ 16384 ≤ used ∧ cap < 262144 then 262144 else 0

theorem first_only (total used cap : Nat) (fits : used ≤ cap)
    (changed : ask total used cap ≠ 0) :
    used + (ask total used cap - used) = ask total used cap ∧
    cap < ask total used cap ∧ ask total used cap ≤ total ∧
    ask total used cap ≤ 16 * used ∧
    ∀ n c : Nat, ask total used cap ≤ c → ask total n c = 0 := by
  unfold ask at *
  split at changed
  · simp_all
    omega
  · contradiction

def grow (cap needed : Nat) : Nat :=
  if needed ≤ cap then cap else max (2 * cap) needed

def ladder (cap : Nat) : Prop :=
  cap = 262144 ∨ cap = 524288 ∨ cap = 1048576 ∨ cap = 2097152 ∨ cap = 4194304

/- One successful extension or a direct reserve before parking. -/
theorem step (cap needed : Nat) (ok : ladder cap) (width : needed ≤ cap + 65536)
    (fits : needed ≤ 4194304) : ladder (grow cap needed) := by
  unfold ladder at *
  unfold grow
  split <;> omega

theorem same_full (cap : Nat) (ok : ladder cap) :
    ¬ (cap < 4194304 ∧ cap > 4194304 / 2) := by
  unfold ladder at ok
  omega

/- If an extension actually goes past 256 KiB for these lengths,
   the new minimum exceeds the grant. One 512 KiB mapping no
   longer fits that capacity plus a positive header. -/
theorem crossing (total needed : Nat) (range : total ≤ 300000)
    (past : 262144 < needed) (fit : needed ≤ total) :
    grow 262144 needed = 524288 ∧ total < grow 262144 needed := by
  unfold grow
  split <;> omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let some n := arg.toNat? | throw (IO.userError "total")
    unless 262144 ≤ n ∧ n ≤ 300000 do throw (IO.userError "outside boundary cases")
    IO.println (grow 262144 n)
