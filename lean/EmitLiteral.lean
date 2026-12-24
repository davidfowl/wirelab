import Literal
open Literal State
def states : List State := [start,version,digits,address,body,dead]
def index : State → Nat
  | start => 0 | version => 1 | digits => 2 | address => 3 | body => 4 | dead => 5
theorem inverse (s : State) : states[index s]? = some s := by cases s <;> rfl
def cells := (List.range 768).map fun i => index (step (states[i/128]?.getD dead) (i%128))
theorem entry (s : State) (b : Nat) (ascii : b < 128) :
    cells[index s * 128 + b]? = some (index (step s b)) := by
  have bound : index s < 6 := by cases s <;> decide
  have ix : index s * 128 + b < 768 := by omega
  have div : (index s * 128 + b) / 128 = index s := by omega
  have m : (index s * 128 + b) % 128 = b := by omega
  simp [cells,List.getElem?_range,ix,div,m,inverse]
