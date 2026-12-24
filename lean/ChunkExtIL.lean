import ChunkExt
import Selector
import ExtClassBytes
import ExtensionBytes

namespace ChunkExtIL
open ChunkExt
set_option maxRecDepth 4096
set_option maxHeartbeats 1500000

theorem observedClasses : ExtClassBytes.cells = classes := by rfl
theorem observedStates : ExtensionBytes.cells = cells := by rfl

def symbol (b : Nat) := Selector.execute ExtClassBytes.code ExtClassBytes.token ExtClassBytes.cells b 0 0
def move (q s : Nat) := Selector.execute ExtensionBytes.code ExtensionBytes.token ExtensionBytes.cells q s 0

theorem byte (b : Nat) (h : b < 256) : symbol b = some (sym (classify b)) := by
  change ExtClassBytes.cells[b]? = _
  rw [observedClasses]
  simp [classes,List.getElem?_range,h]

theorem lookup (q s : Nat) (hq : q < 10) (hs : s < 10) : move q s = some (cell q s) := by
  change (if 10*q < 2147483648 then
    if s+10*q < 2147483648 then ExtensionBytes.cells[s+10*q]? else none else none) = _
  rw [observedStates,if_pos (by omega),if_pos (by omega)]
  simp [cells,List.getElem?_range,show s+10*q<100 by omega,
    show (s+10*q)/10=q by omega,show (s+10*q)%10=s by omega]

theorem transition (q : State) (s : Sym) :
    move (idx q) (sym s) = some (idx (next q s)) := by
  rw [lookup _ _ (by cases q <;> decide) (by cases s <;> decide)]
  cases q <;> cases s <;> rfl

theorem terminates (q : State) : (move (idx q) 8 == some 0) = final q := by
  rw [lookup _ _ (by cases q <;> decide) (by decide)]
  cases q <;> rfl

def step (q b : Nat) := ((symbol b).bind (move q)).getD 9

theorem fold (q : State) (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) :
    xs.foldl step (idx q) = idx (scan q xs) := by
  induction xs generalizing q with
  | nil => rfl
  | cons b bs ih =>
    have h : step (idx q) b = idx (next q (classify b)) := by
      simp [step,byte b (valid b (by simp)),transition]
    rw [List.foldl_cons,h,ih _ (fun c hc => valid c (by simp [hc]))]
    rfl

theorem grammarIff (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) :
    (move (xs.foldl step 0) 8 == some 0) = true ↔ grammar (xs.map classify) := by
  change (move (xs.foldl step (idx .boundary)) 8 == some 0) = true ↔ _
  rw [fold _ _ valid,terminates,scan,exactSyntax]
  rfl

theorem stopped (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) :
    xs.foldl step 9 = 9 := by
  change xs.foldl step (idx .dead) = _
  rw [fold _ _ valid]
  have h (w : Word) : w.foldl next .dead = .dead := by
    induction w with
    | nil => rfl
    | cons x xs ih => cases x <;> exact ih
  rw [scan,h]; rfl

#print axioms observedClasses
#print axioms observedStates
#print axioms transition
#print axioms terminates
#print axioms grammarIff
#print axioms stopped
end ChunkExtIL
