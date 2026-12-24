import BloodBytes
import ChainBridge
import LineBridge

namespace BloodIR
set_option maxRecDepth 8192
set_option maxHeartbeats 2500000

-- Restricted semantics for the templates accepted by direct/blood_ir.py.
-- Use checked reads. No overflow on the normal branch because the
-- template checks every input or zero-extends a byte and a bit.
def select (r t l : Nat) :=
  if r ≥ 4 ∨ t ≥ 4 ∨ l ≥ 3 then some 5
  else BloodBytes.select[12*r+3*t+l]?

theorem framing (r t l) :
    select (Selector.role r) (Selector.transfer t) (Selector.length l) =
      some (Selector.mode (Wire.decide r t l)) := by
  cases r <;> cases t <;> cases l <;> rfl

theorem sameDecision (r t l n) :
    FramingBridge.permits r t l n ↔
      select (Selector.role r) (Selector.transfer t) (Selector.length l) = some n := by
  rw [FramingBridge.meaning,framing,Option.some.injEq,eq_comm]

def transition (s c : Nat) :=
  if s ≥ 5 ∨ c ≥ 2 then some 4
  else BloodBytes.coding_step[s*2+c]?

def chain (s : Nat) (chunk : Bool) := (transition s (if chunk then 1 else 0)).getD 5

theorem satisfies : ChainBridge.conforms chain := by
  intro s t
  rw [ChainBridge.meaning]
  cases s <;> cases t <;> rfl

theorem ordered (ls : List (List Codings.Token)) :
    CodingIL.run 0 ls.flatten = some (ChainBridge.fieldsRun chain ls) :=
  ChainBridge.agreement chain satisfies ls

theorem request (ls : List (List Codings.Token)) :
    select 0 (Selector.transfer (ChainBridge.coding (ChainBridge.fieldsRun chain ls))) 0 = some 2 ↔
    ls.flatten.count .chunk = 1 ∧ ls.flatten.getLast? = some .chunk := by
  exact (sameDecision .request _ .absent 2).symm.trans (ChainBridge.request chain satisfies ls)

open StrictLine

-- The template fixes control flow and return codes. The five unsigned
-- comparison constants come from the emitted IR in block order.
theorem raw : [BloodBytes.lf,BloodBytes.cr,BloodBytes.tab,BloodBytes.space,BloodBytes.delByte]
    = [10,13,9,32,127] := by rfl

def read (b : Octet) (a : Bool) : Option Nat :=
  some (if a then if b.val = BloodBytes.lf then 3 else 0
    else if b.val = BloodBytes.cr then 2
    else if b.val = BloodBytes.tab ∨
      (BloodBytes.space ≤ b.val ∧ b.val ≠ BloodBytes.delByte) then 1 else 0)

theorem byte (b a) : read b a = some (decision b a) := by rfl

def line : Table := fun b a => (read b a).getD 4

theorem complete (cap src content tail) :
    feed line cap (.scan []) src = .done content tail ↔ grammar cap src content tail := by
  apply LineBridge.scanner
  intro b a
  rw [LineBridge.unique]
  simp [line,byte]

#print axioms framing
#print axioms sameDecision
#print axioms satisfies
#print axioms ordered
#print axioms request
#print axioms raw
#print axioms byte
#print axioms complete
-- Three field partitions may differ, but each must preserve token order.
-- The host parser supplies the classifications and length category.
def cilRequest (xs : List (List Codings.Token)) (cl : Wire.Length) := do
  let state ← CodingIL.run 0 xs.flatten
  Selector.execute Observed.code Observed.token Observed.table
    0 (Selector.transfer (ChainBridge.coding state)) (Selector.length cl)

def bloodRequest (xs : List (List Codings.Token)) (cl : Wire.Length) :=
  select 0 (Selector.transfer (ChainBridge.coding (ChainBridge.fieldsRun chain xs)))
    (Selector.length cl)

theorem regroup (f) (hf : ChainBridge.conforms f)
    (rs bs cs : List (List Codings.Token))
    (hb : bs.flatten = rs.flatten) (hc : cs.flatten = rs.flatten)
    (cl : Wire.Length) (n : Nat) :
    let r := FramingBridge.permits .request (ChainBridge.coding (ChainBridge.fieldsRun f rs)) cl n
    (r ↔ bloodRequest bs cl = some n) ∧ (r ↔ cilRequest cs cl = some n) := by
  have eq : ChainBridge.fieldsRun chain bs = ChainBridge.fieldsRun f rs := by
    apply Option.some.inj
    rw [← ordered, ← ChainBridge.agreement f hf, hb]
  unfold bloodRequest cilRequest
  rw [eq, hc, ChainBridge.agreement f hf]
  exact ⟨sameDecision .request _ cl n, FramingBridge.agreement .request _ cl n⟩

theorem duplicate (f) (hf : ChainBridge.conforms f)
    (rs bs cs : List (List Codings.Token))
    (hb : bs.flatten = rs.flatten) (hc : cs.flatten = rs.flatten)
    (many : rs.flatten.count .chunk ≥ 2) (cl : Wire.Length) :
    FramingBridge.permits .request (ChainBridge.coding (ChainBridge.fieldsRun f rs)) cl 5 ∧
    bloodRequest bs cl = some 5 ∧ cilRequest cs cl = some 5 := by
  have reject := (ChainBridge.duplicate f hf rs many cl 5).mpr rfl
  obtain ⟨b,c⟩ := regroup f hf rs bs cs hb hc cl 5
  exact ⟨reject,b.mp reject,c.mp reject⟩

#print axioms regroup
#print axioms duplicate
-- Keeping the same tokens but reversing field order changes the boundary.
theorem orderMatters :
    bloodRequest [[.other],[.chunk]] .absent = some 2 ∧
    bloodRequest [[.chunk],[.other]] .absent = some 5 := by
  exact ⟨rfl, rfl⟩
#print axioms orderMatters

-- A TCP read may end between CR and LF or contain more than one line.
-- Different partitions preserve even partial and failed scanner states.
def reads (f : Table) (cap : Nat) (s : State) (xs : List Bytes) :=
  xs.foldl (feed f cap) s

theorem flattenReads (f cap s xs) :
    reads f cap s xs = feed f cap s xs.flatten := by
  induction xs generalizing s with
  | nil => rfl
  | cons x xs ih =>
    change reads f cap (feed f cap s x) xs = _
    rw [ih, List.flatten_cons, StrictLine.split]

theorem sameState (rt : Table) (contract : ∀ b a, lineSpec b.val a (rt b a))
    (cap : Nat) (s : State) (rs bs cs : List Bytes)
    (hb : bs.flatten = rs.flatten) (hc : cs.flatten = rs.flatten) :
    reads rt cap s rs = reads line cap s bs ∧
    reads rt cap s rs = reads StrictLineIL.compiled cap s cs := by
  have r : rt = decision := by
    funext b a
    exact (LineBridge.unique b a _).mp (contract b a)
  have b : line = decision := by funext v a; simp [line,byte]
  have c : StrictLineIL.compiled = decision := by
    funext v a
    simp [StrictLineIL.compiled,StrictLineIL.lookup]
  simp only [flattenReads,r,b,c,hb,hc,and_self]

theorem exactBoundary (rt : Table) (contract : ∀ b a, lineSpec b.val a (rt b a))
    (cap : Nat) (rs bs cs : List Bytes)
    (hb : bs.flatten = rs.flatten) (hc : cs.flatten = rs.flatten)
    (content tail : Bytes) :
    (reads rt cap (.scan []) rs = .done content tail ∧
     reads line cap (.scan []) bs = .done content tail ∧
     reads StrictLineIL.compiled cap (.scan []) cs = .done content tail) ↔
       grammar cap rs.flatten content tail := by
  obtain ⟨b,c⟩ := sameState rt contract cap (.scan []) rs bs cs hb hc
  rw [← b, ← c, and_self, and_self, flattenReads, LineBridge.scanner rt contract]

#print axioms sameState
#print axioms exactBoundary
end BloodIR
