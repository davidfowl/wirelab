import ReadEnd

namespace Download
open ClientBoundary ReadEnd Outstanding

-- Segments are decoded bytes already identified by the framing layer.
-- Even the last accepted segment may precede an incomplete trailer.
abbrev Bytes := List UInt8

def forward (guard : Bool) (status : Nat) (before : Bytes) : List Bytes → Bytes
  | [] => before
  | part :: rest =>
    if guard && status == 205 then before else forward guard status (before ++ part) rest

theorem order (status : Nat) (before : Bytes) (parts : List Bytes) :
    forward true status before parts =
      if status = 205 then before else before ++ parts.flatten := by
  induction parts generalizing before with
  | nil => simp [forward]
  | cons part rest ih =>
    by_cases h : status = 205 <;> simp [forward, h, ih, List.append_assoc]

theorem segmentation (s : Nat) (a b : List Bytes) (same : a.flatten = b.flatten) :
    forward true s [] a = forward true s [] b := by
  rw [order, order, same]

-- The content rule applies before forwarding. Completion additionally
-- needs valid framing, successful destination writes and a clean read end.
def finish (s : Nat) (decoded : Nat) (accepted : Bool) (m : Mode)
    (head framed : Nat) (reads : List Nat) (ending : Ending) : Event :=
  if accepted && (s != 205 || decoded == 0) then result m head framed reads ending else .fault

theorem receipt (s n : Nat) (ok : Bool) (m : Mode) (h f : Nat) (reads : List Nat) (e : Ending) :
    (run [1] [finish s n ok m h f reads e]).delivered = [1] ↔
      ok = true ∧ (s = 205 → n = 0) ∧
      h ≤ reads.sum ∧ (if m = .eof then e = .fin else h + f ≤ reads.sum) := by
  by_cases hs : s = 205 <;> by_cases hn : n = 0 <;> cases ok <;>
    simp [finish, hs, hn, ReadEnd.publication, show (run [1] [.fault]).delivered = [] from rfl]

theorem reuse (s n : Nat) (ok : Bool) (m : Mode) (h f : Nat) (reads : List Nat) (e : Ending) :
    ClientReuse.CanSend 1 [finish s n ok m h f reads e] ↔
      ok = true ∧ (s = 205 → n = 0) ∧ m = .persistent ∧ reads.sum = h + f := by
  have no : ¬ ClientReuse.CanSend 1 [.fault] := by simp [ClientReuse.CanSend, run]
  by_cases hs : s = 205 <;> by_cases hn : n = 0 <;> cases ok <;>
    simp [finish, hs, hn, no, ReadEnd.ready]

-- A receipt-only test would accept a reader that writes first and
-- rejects later. Requiring an empty destination distinguishes them.
theorem tooLate :
    forward false 205 [] [[97]] = [97] ∧ forward true 205 [] [[97]] = [] ∧
    finish 205 1 true .persistent 1 1 [2] .fin = .fault := by decide

-- Identical body bytes on either side of the last LF. A write counter
-- cannot replace the outstanding framing obligation.
theorem lastLF :
    finish 200 1 true .persistent 1 11 [11] .fin = .fault ∧
    finish 200 1 true .persistent 1 11 [11, 1] .fin = .final := by decide

#print axioms order
#print axioms segmentation
#print axioms receipt
#print axioms reuse
#print axioms tooLate
#print axioms lastLF
end Download
