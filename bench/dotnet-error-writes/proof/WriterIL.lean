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
  NumberCode == [3,2,31,10] ++ call ReserveToken ++ [18,0,4] ++ call standard ++
    call formatInt ++ [45,6] ++ invalid ++ advance ++ [42] &&
  AppendCode == [15,1,2,15,1] ++ call size ++ call ReserveToken ++ call copy ++
    [2,2] ++ call get_CountToken ++ [15,1] ++ call size ++ [88] ++ call set_CountToken ++ [42]

-- Status uses D. Only 200 gets the OK phrase. The R-formatted Date must
-- have exactly 29 bytes before the count advances. The last branch is close.
def envelope : Bool :=
  StartCode == [2] ++ literal protocolToken 9 ++ call AppendToken ++
    [2,3,31,68] ++ call NumberToken ++ [2,3,32,200,0,0,0,46,14] ++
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

def ascii (s : String) := s.toList.map Char.toNat
theorem checked : (writer && formats && envelope && sends) = true := by decide
theorem closes : closeArg = some true := by decide
theorem emptyLength : fieldsData = ascii "Content-Length: 0\r\n\r\n" ++ [0] := by decide
theorem literals :
    protocolData = ascii "HTTP/1.1 " ++ [0] ∧ dateData = ascii " \r\nDate: " ++ [0] ∧
    okData = ascii " OK\r\nDate: " ++ [0] ∧ newlineData = ascii "\r\n" ++ [0] ∧
    closeData = ascii "\r\nConnection: close\r\n" ++ [0] := by decide

-- Abstract successful executions of the recognized instructions. Reset,
-- Count, Reserve, the decimal formatter, the date bytes and the stream
-- contract are assumptions. The compiler's trailing NUL is outside each span.
def run (status : Nat) (date : Bytes) : Option Bytes := do
  guard (writer && formats && envelope && sends)
  let close ← closeArg
  return protocolData.take 9 ++ ascii status.repr ++
    (if status = 200 then okData.take 11 else dateData.take 9) ++ date ++
    (if close then closeData.take 21 else newlineData.take 2) ++ fieldsData.take 21

-- Independent wire requirement, with the Date supplied by the caller.
def expected (status : Nat) (date : Bytes) : Bytes :=
  ascii "HTTP/1.1 " ++ ascii status.repr ++ ascii " \r\nDate: " ++ date ++
    ascii "\r\nConnection: close\r\n" ++ ascii "Content-Length: 0\r\n\r\n"

theorem rejection (status : Nat) (error : 400 ≤ status) (date : Bytes) :
    run status date = some (expected status date) := by
  obtain ⟨proto, d, _, _, c⟩ := literals
  unfold run
  rw [checked, closes, proto, d, c, emptyLength]
  simp only [if_neg (show status ≠ 200 by omega)]
  rfl

-- A body EOF before commitment takes the 400 arm. The skipped call after
-- commitment is distinct from a decoder failing to recognize the build.
def body (committed : Bool) (date : Bytes) : Option (Option Bytes) := do
  match ← EOFIL.onBodyEOF committed with
  | .silentClose => return none
  | .badRequestClose => return some (← run 400 date)

theorem early (date : Bytes) : body false date = some (some (expected 400 date)) := by
  unfold body
  rw [EOFIL.beforeCommit]
  exact congrArg (fun r => r.map some) (rejection 400 (by decide) date)

theorem late (date : Bytes) : body true date = some none := by
  unfold body
  rw [EOFIL.afterCommit]
  rfl

#print axioms checked
#print axioms closes
#print axioms emptyLength
#print axioms rejection
#print axioms early
#print axioms late
end WriterIL
