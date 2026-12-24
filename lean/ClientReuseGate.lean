import ClientWindow
import ReuseClauses

namespace ClientReuseGate
open ClientBoundary

-- The wire reader has completed one valid self-delimited or closing
-- reply. Its close signal includes EOF and upload refusal.
theorem exact (closing : Bool) (buffered result : Nat) :
    clientReuseSpec closing buffered result ↔
      result = if !closing && buffered == 0 then 1 else 0 := by
  cases closing <;> cases buffered <;> simp [clientReuseSpec]

-- Rattle only invokes the gate after full delivery. A failed read must
-- already have left the transport unavailable to the caller.
theorem agrees (m : Mode) (h f extra result : Nat) (reads : List Nat)
    (complete : Complete m h f reads.sum)
    (spec : clientReuseSpec (m != .persistent) extra result) :
    result = 1 ↔ ClientReuse.CanSend 1 [classify m h f extra reads] := by
  rw [exact] at spec
  rw [reuse, spec]
  cases m <;> simp [Complete] at complete ⊢ <;> simp [complete]

-- Decode the entire Release helper. ldarg.0, brtrue.s to the false
-- return, otherwise ldarg.1, ldc.i4.0 or 1, ceq, ret. We model the
-- natural extension from representable nonnegative Int32 lengths.
def cil : ClientWindow.Gate := fun closing buffered =>
  match ReuseBytes.cil with
  | [2, 0x2d, 5, 3, n, 0xfe, 1, 0x2a, 0x16, 0x2a] =>
    if closing then false else (0x16 ≤ n && n ≤ 0x17 && buffered == n - 0x16)
  | _ => false

-- The matched Blood IR xors the close bit with true. The true edge
-- compares the i64 count with one extracted constant. The other returns false.
def blood : ClientWindow.Gate := fun closing buffered =>
  if !closing then buffered == ReuseBytes.empty else false

theorem cilAgreement : ClientWindow.Refines cil := by
  intro closing buffered
  cases closing <;> simp [cil, ReuseBytes.cil]

theorem bloodAgreement : ClientWindow.Refines blood := by
  intro closing buffered
  cases closing <;> simp [blood, ReuseBytes.empty]

-- Any total implementation meeting the native clauses can replace
-- the gate. This includes every permitted result, even non-Boolean codes.
theorem nativeAgreement (impl : Bool → Nat → Nat)
    (verified : ∀ close n, clientReuseSpec close n (impl close n)) :
    ClientWindow.Refines (fun close n => impl close n == 1) := by
  intro close n
  change (impl close n == 1) = true ↔ _
  rw [(exact _ _ _).mp (verified close n)]
  cases close <;> simp

#print axioms cilAgreement
#print axioms bloodAgreement
#print axioms nativeAgreement
#print axioms exact
#print axioms agrees
end ClientReuseGate
