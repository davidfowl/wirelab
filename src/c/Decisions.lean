import Cycle
import ServerHandoff

namespace CReader

def flag (n k : Nat) : Bool := n.testBit k

def progress (done : Bool) : Cycle.Progress := if done then .done else .pending

-- A refusal and an ordinary reply have the same reuse rule. Pending and
-- failed both rule out dispatch. The C entry point handles accepted switches.
def reuse (i : Nat) : Bool :=
  Cycle.next ⟨progress (flag i 0), progress (flag i 1), flag i 2,
    flag i 3, .ordinary⟩ (if flag i 4 then 2 else 1)

def gate (t g c e p a n m : Bool) : Bool :=
  !c && !e && !p && (if t then a else g && n && m)

theorem gate_refines : ServerHandoff.Refines gate := by
  intro t g c e p a n m
  cases t <;> simp [gate, and_assoc]

def eligible (i : Nat) := gate (flag i 0) (flag i 1) (flag i 2) (flag i 3)
  (flag i 4) (flag i 5) (flag i 6) (flag i 7)

def publish (i : Nat) := ServerHandoff.publish (flag i 0) (flag i 1) (flag i 2) (flag i 3)

def row (n : Nat) (f : Nat → Bool) := (List.range n).map fun i => (f i).toNat
end CReader

#eval [CReader.row 32 CReader.reuse, CReader.row 256 CReader.eligible,
              CReader.row 16 CReader.publish]
