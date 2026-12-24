import UpgradeAdapter
import UpgradeFields
import HandoffAdapter
import ServerHandoffAdapter

open StrictLine (Octet Bytes)

-- Input is a space-separated sequence of field values. Each value is a
-- comma-separated list of decimal octets, or "-" for a zero-length field.
def octets (field : String) : Option Bytes := do
  if field == "-" then return []
  (field.splitOn ",").mapM fun digits => do
    let n ← digits.toNat?
    if h : n < 256 then some ⟨n, h⟩ else none

def main : IO Unit := do
  let stdin ← IO.getStdin
  let some chat := UpgradeFields.protocol [99,104,97,116,47,65,98]
    | throw (IO.userError "invalid configured protocol")
  repeat
    let line ← stdin.getLine
    if line.isEmpty then break
    let some values := (line.trim.splitOn " ").mapM octets
      | throw (IO.userError "expected decimal bytes")
    match UpgradeFields.decisions UpgradeCandidate.read ServerCandidate.eligible HandoffCandidate.gate chat 16 values with
    | none => IO.println "400 failed"
    | some (server, client) =>
      IO.println s!"{if server then 101 else 403} {if client then "101" else "failed"}"
