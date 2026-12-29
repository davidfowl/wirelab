import WriterBytes
import EOFIL

namespace WriterIL
open WriterBytes

-- Restricted decoder for .NET 11 Release. Reader.cs resolves the external
-- methods and field RVAs. These tests include every byte of each body.
-- A method operand is four little-endian bytes in this particular DLL.
abbrev Bytes := List Nat
def call (token : Bytes) := [40] ++ token
def address := [2, 124] ++ output   -- ldarg.0, ldflda on the mutable struct
def literal (token : Bytes) (n : Nat) :=
  [127] ++ token ++ (if n = 2 then [24] else [31, n]) ++ [115] ++ spanCtor

-- Match the actual call target in Session. Load status unchanged, reset
-- with initial capacity 128, append the field block, return the ValueTask.
def writer : Bool :=
  EOFBytes.write == WriteErrorToken &&
  WriteErrorCode == address ++ [3,32,128,0,0,0] ++ call StartErrorToken ++
    address ++ literal fieldsToken 21 ++ call AppendToken ++ [2] ++ address ++
    call get_WrittenToken ++ call WriteBytesToken ++ [42]

-- Both branches join before loading the original status and close argument.
def init (flag : Nat) : Bytes :=
  [2] ++ call ResetToken ++ [2,123] ++ storage ++ [45,17,2] ++ call pool ++
  [4,111] ++ rent ++ [125] ++ storage ++ [2,3,flag] ++ call StartToken ++ [42]

def closeArg : Option Bool :=
  if StartErrorCode == init 23 then some true
  else if StartErrorCode == init 22 then some false
  else none

-- Use the same Count for reservation progress and the final memory slice.
def advance := [2,2] ++ call get_CountToken ++ [6,88] ++ call set_CountToken
def invalid := [115] ++ invalidData ++ [122]
def formats : Bool :=
  get_CountCode == [2,123] ++ used ++ [42] &&
  set_CountCode == [2,3,125] ++ used ++ [42] &&
  NumberCode == [3,2,31,19] ++ call ReserveToken ++ [18,0,4] ++ call standard ++
    call formatInt ++ [45,6] ++ invalid ++ advance ++ [42] &&
  AppendCode == [15,1,2,15,1] ++ call size ++ call ReserveToken ++ call copy ++
    [2,2] ++ call get_CountToken ++ [15,1] ++ call size ++ [88] ++ call set_CountToken ++ [42]

-- Status becomes an Int64 (conv.i8) and uses D. Only 200 gets the OK phrase. The R-formatted Date must
-- have exactly 29 bytes before the count advances. The last branch is close.
def envelope : Bool :=
  StartCode == [2] ++ literal protocolToken 9 ++ call AppendToken ++
    [2,3,106,31,68] ++ call NumberToken ++ [2,3,32,200,0,0,0,46,14] ++
    literal dateToken 9 ++ [43,12] ++ literal okToken 11 ++ call AppendToken ++
    call utcNow ++ [2,31,29] ++ call ReserveToken ++ [18,0,31,82] ++ call standard ++
    call formatDate ++ [44,5,6,31,29,46,6] ++ invalid ++ advance ++
    [2,4,45,13] ++ literal newlineToken 2 ++ [43,12] ++ literal closeToken 21 ++
    call AppendToken ++ [42]

def sends : Bool :=
  get_WrittenCode == [2,123] ++ storage ++ [22,2] ++ call get_CountToken ++
    call slice ++ call readOnly ++ [42] &&
  WriteBytesCode == [2,123] ++ transport ++ [3,2,123] ++ cancellation ++
    [111] ++ writeAsync ++ [42]

-- The outer handler loads the rejection's status. A method token alone
-- says nothing about whether that getter returns the constructor argument.
def returnsStatus : Bool :=
  EOFBytes.status == get_StatusToken &&
  ctorCode == [2,3,125] ++ savedStatus ++ [2] ++ call baseCtor ++ [42] &&
  get_StatusCode == [2,123] ++ savedStatus ++ [42]

theorem getter : returnsStatus = true := by decide

-- The checked suffix after the four-byte ldc.i4 operand is br.s,
-- ldloc.s, callvirt get_Status and call WriteError (2 + 2 + 5 + 5).
-- Earlier selector slots can use different instruction widths.
def fallback := ((EOFBytes.outer.drop (EOFBytes.outer.length - 18)).take 4).foldr (fun b n => b + 256 * n) 0
theorem defaultCode : fallback = 400 := by decide

def select (rejected : Option Nat) : Option Nat := do
  guard (EOFIL.validOuter && returnsStatus)
  return rejected.getD fallback

def ascii (s : String) := s.toList.map Char.toNat
theorem checked : (writer && formats && envelope && sends) = true := by decide
theorem closes : closeArg = some true := by decide
theorem emptyLength : fieldsData = ascii "Content-Length: 0\r\n\r\n" ++ [0] := by decide
theorem literals :
    protocolData = ascii "HTTP/1.1 " ++ [0] ∧ dateData = ascii " \r\nDate: " ++ [0] ∧
    okData = ascii " OK\r\nDate: " ++ [0] ∧ newlineData = ascii "\r\n" ++ [0] ∧
    closeData = ascii "\r\nConnection: close\r\n" ++ [0] := by decide

-- Shared by successful responses and error writes. The caller supplies a
-- valid status and the formatter's 29 Date bytes. Model the bytes appended
-- by Start, excluding the compiler's trailing NUL and any prior buffer data.
def start (status : Nat) (date : Bytes) (close : Bool) : Option Bytes := do
  guard (formats && envelope)
  return protocolData.take 9 ++ ascii status.repr ++
    (if status = 200 then okData.take 11 else dateData.take 9) ++ date ++
    (if close then closeData.take 21 else newlineData.take 2)

-- RFC 9112 §4 requires the space after the digits even without a reason.
-- The complete 200 prefix is a literal on the specification side only.
def expectedStart (status : Nat) (date : Bytes) (close : Bool) : Bytes :=
  (if status = 200 then ascii "HTTP/1.1 200 OK\r\nDate: "
   else ascii "HTTP/1.1 " ++ ascii status.repr ++ ascii " \r\nDate: ") ++ date ++
  (if close then ascii "\r\nConnection: close\r\n" else ascii "\r\n")

theorem startEncoded (status : Nat) (date : Bytes) (close : Bool) :
    start status date close = some (expectedStart status date close) := by
  obtain ⟨proto, d, ok, nl, c⟩ := literals
  unfold start expectedStart
  rw [show (formats && envelope) = true by decide, proto, d, ok, nl, c]
  by_cases h : status = 200
  · subst status
    rfl
  · simp only [if_neg h]
    rfl

-- Error writes also depend on Reset, Reserve and the stream contract.
def run (status : Nat) (date : Bytes) : Option Bytes := do
  guard (writer && sends)
  let close ← closeArg
  let head ← start status date close
  return head ++ fieldsData.take 21

-- Independent wire requirement, with the Date supplied by the caller.
def expected (status : Nat) (date : Bytes) : Bytes :=
  ascii "HTTP/1.1 " ++ ascii status.repr ++ ascii " \r\nDate: " ++ date ++
    ascii "\r\nConnection: close\r\n" ++ ascii "Content-Length: 0\r\n\r\n"

theorem encoded (status : Nat) (error : 400 ≤ status) (date : Bytes) :
    run status date = some (expected status date) := by
  unfold run
  rw [show (writer && sends) = true by decide, closes, emptyLength]
  simp only [startEncoded, expectedStart, if_neg (show status ≠ 200 by omega)]
  rfl

-- Status is the input to the exception constructor. Determining when to
-- throw that exception is a separate obligation of the parser.
def send (rejected : Option Nat) (date : Bytes) : Option Bytes := do
  run (← select rejected) date

theorem rejection (status : Nat) (error : 400 ≤ status) (date : Bytes) :
    send (some status) date = some (expected status date) := by
  unfold send select
  rw [EOFIL.recognizes, getter]
  exact encoded status error date

-- Failure to recognize a build is distinct from a recognized silent close.
def deliver (action : Option EOFIL.Action) (date : Bytes) : Option (Option Bytes) := do
  match ← action with
  | .silentClose => return none
  | .badRequestClose => return some (← send none date)

theorem early (date : Bytes) :
    deliver (EOFIL.onBodyEOF false) date = some (some (expected 400 date)) := by
  rw [EOFIL.beforeCommit]
  have h : send none date = some (expected 400 date) := by
    unfold send select
    rw [EOFIL.recognizes, getter, defaultCode]
    exact encoded 400 (by decide) date
  exact congrArg (fun r => r.map some) h

theorem late (date : Bytes) : deliver (EOFIL.onBodyEOF true) date = some none := by
  rw [EOFIL.afterCommit]
  rfl

-- Apply the original proper-prefix theorem to the recognized writer.
theorem cut (sent : Bool) (fuel : Nat) (reads : List Chunks.Bytes)
    (missing payload : Chunks.Bytes) (date : Bytes)
    (complete : Chunks.decode fuel (reads.flatten ++ missing) = some (payload, []))
    (short : missing ≠ []) :
    deliver (EOFIL.onEnd sent fuel reads) date =
      some (if sent then none else some (expected 400 date)) := by
  rw [EOFIL.cut sent fuel reads missing payload complete short]
  cases sent
  · simpa only [EOFIL.beforeCommit] using early date
  · simpa only [EOFIL.afterCommit] using late date

#print axioms getter
#print axioms cut
#print axioms checked
#print axioms startEncoded
#print axioms closes
#print axioms emptyLength
#print axioms rejection
#print axioms early
#print axioms late
end WriterIL
