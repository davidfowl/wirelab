import ResetBytes
import Policy

namespace ResetContent

-- RFC 9110 §15.3.6. A strict recipient enforces the sender's obligation
-- on decoded content after HTTP/1.1 framing. Other checks are separate.
def permitted (status size : Nat) := status = 205 → size = 0

-- Normal-path CIL subset. bne.un.s +6 reaches ldc.i4.1; ret.
-- The other branch loads the Int64 length and compares with widened zero.
-- Restrict use to valid status and nonnegative Int64 length.
def cil (status size : Nat) : Option Nat :=
  match resetIL with
  | [2,32,code,0,0,0,51,6,3,22,106,254,1,42,23,42] =>
      some (if status ≠ code then 1 else if size = 0 then 1 else 0)
  | _ => none

-- Semantics of the matched LLVM icmp ne and icmp eq branches.
def blood (status size : Nat) :=
  if status ≠ bloodTarget then 1 else if size = bloodEmpty then 1 else 0

theorem agreement (s n result : Nat) :
    resetSpec s n result ↔ cil s n = some result ∧ blood s n = result := by
  simp only [resetSpec,cil,resetIL,blood,bloodTarget,bloodEmpty,Option.some.injEq]
  split <;> try split
  all_goals omega

theorem unique (s n result : Nat) :
    resetSpec s n result ↔ result = if s = 205 ∧ 0 < n then 0 else 1 := by
  unfold resetSpec
  split <;> omega

theorem publish (s n : Nat) :
    permitted s n ↔ cil s n = some 1 ∧ blood s n = 1 := by
  rw [← agreement,unique]
  unfold permitted
  split <;> omega

-- Before streaming, ask whether even one byte would be permitted.
-- The full Rattle contract and the CIL and Blood decisions give the
-- same admission bound for every nonnegative decoded size.
theorem streaming (s limit n result : Nat) (native : resetSpec s 1 result) :
    let cap := if result = 0 then 0 else limit
    (n ≤ cap ↔ n ≤ limit ∧ permitted s n) ∧
    cil s 1 = some result ∧ blood s 1 = result := by
  refine ⟨?_, (agreement s 1 result).mp native⟩
  rw [(unique s 1 result).mp native]
  unfold permitted
  by_cases hs : s = 205 <;> simp [hs] <;> omega

#print axioms streaming

-- Changing 205 to a no-body role loses the end of a chunked response.
theorem framing :
    Wire.decide (Wire.responseRole false false 205) .chunked .absent = .chunks ∧
    Wire.decide (Wire.responseRole false false 205) .absent .valid = .fixed ∧
    Wire.decide (Wire.responseRole false false 205) .absent .absent = .eof ∧
    Wire.decide (Wire.responseRole true false 205) .chunked .absent = .empty ∧
    Wire.decide (Wire.responseRole false true 205) .chunked .absent = .switch ∧
    Wire.decide (Wire.responseRole false false 204) .absent .absent = .empty := by decide

#print axioms agreement
#print axioms unique
#print axioms publish
#print axioms framing
end ResetContent
