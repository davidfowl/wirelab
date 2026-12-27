import Std

/- Same position and requested size for each call with bytes left.
   A successful write loops again exactly when more bytes remain. -/
def width (size atByte : Nat) := min 16384 (size - atByte)

theorem progress (size atByte : Nat) (more : atByte < size) :
    0 < width size atByte ∧ atByte + width size atByte ≤ size ∧
    atByte % 251 + width size atByte ≤ 16634 ∧
    (atByte + width size atByte < size ↔ 16384 < size - atByte) := by
  unfold width
  omega

theorem sameByte (size atByte i : Nat) (inside : i < width size atByte) :
    atByte + i < size ∧ atByte % 251 + i < 16634 ∧
    (atByte % 251 + i) % 251 = (atByte + i) % 251 := by
  unfold width at inside
  exact ⟨by omega, by omega, Nat.mod_add_mod _ _ _⟩

theorem lastOffset : (40 * 16384) % 251 + 16384 = 16634 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some size := arg.toNat? | throw (IO.userError "length")
    unless size ≤ 5000000 do throw (IO.userError "too large")
    for i in [0:(size + 16383) / 16384] do
      IO.println s!"{size},{(i * 16384) % 251},{width size (i * 16384)}"
