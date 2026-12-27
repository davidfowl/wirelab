import Std

/- Local policy. "ask" is the requested minimum, zero when the
   existing allocation is left alone. No allocator semantics here. -/
def ask (total used cap : Nat) : Nat :=
  if 262144 ≤ total ∧ total ≤ 4194304 ∧ 16384 ≤ used then
    if cap < 262144 then 262144
    else if cap < total ∧ cap > total / 2 ∧ cap - used < 65536 then total
    else 0
  else 0

theorem bounded (total used cap : Nat) (ok : used ≤ cap)
    (change : ask total used cap ≠ 0) :
    cap < ask total used cap ∧ ask total used cap ≤ total ∧
    ask total used cap ≤ 16 * used := by
  revert change
  unfold ask
  repeat' split
  all_goals omega

/- Before activation a direct read may reserve even when it parks.
   With the same growth assumption, repeating these offers stays
   below the first reservation. Initially the body's capacity is zero. -/
theorem before (used cap offer : Nat) (early : used < 16384)
    (room : cap ≤ 163840) (width : offer ≤ 65536) :
    (if cap < used + offer then max (2 * cap) (used + offer) else cap) ≤ 163840 := by
  split <;> omega

/- At the first crossing the prior length was below 16384 and the
   read delivered at most 65536 bytes. On later calls capacity has
   already reached the requested minimum. -/
theorem prepared (total used cap : Nat)
    (range : 262144 ≤ total ∧ total ≤ 4194304)
    (enough : 16384 ≤ used) (fits : cap ≤ total)
    (first : cap < 262144 → used < 16384 + 65536) :
    let room := max cap (ask total used cap)
    262144 ≤ room ∧ room ≤ total ∧
      (room = total ∨ 2 * room ≤ total ∨ used + 65536 ≤ room) := by
  simp only [ask, range.1, range.2, enough, and_self, if_true]
  repeat' split
  all_goals omega

/- Assumes exact requested capacity and ordinary growth by at most
   max(2*cap,needed). Reallocation, alignment and RSS are separate. -/
theorem fits_next (total used room offer : Nat)
    (shape : room = total ∨ 2 * room ≤ total ∨ used + 65536 ≤ room)
    (boundedRoom : room ≤ total)
    (body : used + offer ≤ total) (width : offer ≤ 65536) :
    (if room < used + offer then max (2 * room) (used + offer) else room) ≤ total := by
  split <;> omega

example : ask 300000 16383 32768 = 0 ∧ ask 300000 16384 32768 = 262144 := by decide
example : ask 300000 196608 262144 = 0 ∧ ask 300000 196609 262144 = 300000 := by decide
example : ask 524288 196609 262144 = 0 := by decide

/- Polling restarts collect_into with an 8192 byte window. Fixed
   upload traces have separate request headers and no pipelining. -/
def widths (total used window : Nat) : List Nat → List Nat
  | [] => []
  | n :: ns =>
    let left := total - used
    let offer := if 8192 ≤ left ∧ 8192 ≤ used then min window left else 8192
    offer :: widths total (used+n) (max 8192 (min (2*n) 65536)) ns

def main (args : List String) : IO Unit := do
  for arg in args do
    let some (total :: used :: counts) := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected total,used,counts")
    IO.println (String.intercalate "," ((widths total used 8192 counts).map toString))
