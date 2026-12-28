import Std

namespace Partition

-- The same GETs are observed at one inclusive deadline. Each checked
-- reply has a handler entry, and each entry has a client write start.
-- The caller supplies bounds on entries, not independent error bars
-- on the two pending counts.
theorem pending (n w l e h c : Nat)
    (counts : c ≤ l ∧ l ≤ e ∧ e ≤ h ∧ h ≤ w ∧ w ≤ n) :
    (n - w) + (w - e) + (e - c) = n - c ∧
    (w - h ≤ w - e ∧ w - e ≤ w - l) ∧
    (l - c ≤ e - c ∧ e - c ≤ h - c) ∧
    (w - e = w - h ↔ e - c = h - c) ∧
    (w - e = w - l ↔ e - c = l - c) := by
  omega

-- At the low entry count, the most requests are waiting to enter
-- and the fewest are waiting after entry. The high count reverses this.
theorem endpoints (n w l h c : Nat)
    (counts : c ≤ l ∧ l ≤ h ∧ h ≤ w ∧ w ≤ n) :
    (n - w) + (w - l) + (l - c) = n - c ∧
    (n - w) + (w - h) + (h - c) = n - c ∧
    (n - w) + (w - l) + (h - c) = (n - c) + (h - l) := by
  exact ⟨(pending n w l l h c (by omega)).1,
         (pending n w l h h c (by omega)).1, by omega⟩

def bounds (n w l h c : Nat) : List Nat :=
  [n - w, w - h, w - l, l - c, h - c]

#guard bounds 1000 900 600 650 400 == [100, 250, 300, 200, 250]
#guard bounds 1000 1000 1000 1000 1000 == [0, 0, 0, 0, 0]

end Partition

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [n, w, l, h, c] := words.mapM String.toNat?
      | throw (IO.userError "expected N W L H C")
    unless c ≤ l ∧ l ≤ h ∧ h ≤ w ∧ w ≤ n do
      throw (IO.userError "invalid GET counts")
    IO.println (String.intercalate " " ((Partition.bounds n w l h c).map toString))
