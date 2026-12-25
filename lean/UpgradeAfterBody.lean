import RequestEndIL
import SwitchBytes

namespace UpgradeAfterBody
open SwitchBytes

-- RFC 9110 §7.8 and RFC 9112 §6.3. A complete request includes the
-- trailer terminator. The local policy also requires a live connection.
-- A CONNECT must use the tunnel callback. Other methods require a selected
-- offer. This is eligibility before status, envelope, write and flush checks.
abbrev Eligible (closing complete draining tunnel connect selected : Bool) : Prop :=
  closing = false ∧ complete = true ∧ draining = false ∧
  tunnel = connect ∧ (connect = false → selected = true)

-- Decode the entire HandoffReady helper. The normal prefix loads close and
-- branches to the false return. The altered build omits that instruction pair.
-- The shared tail branches on draining and tunnel. For Upgrade, ceq compares
-- connect with zero, then the AND opcode combines it with argument 4. A tunnel
-- returns argument 3. Unknown code never counts as a negative answer.
private def tail : List Nat :=
  [3, 0x2d, 13, 4, 0x2d, 8, 5, 0x16, 0xfe, 1, 0x0e, 4, 0x5f, 0x2a, 5, 0x2a, 0x16, 0x2a]

def execute (code : List Nat) (close draining tunnel connect selected : Bool) : Option Bool :=
  let result := if draining then false else if tunnel then connect else (connect == false) && selected
  if code == 2 :: 0x2d :: 16 :: tail then some (if close then false else result)
  else if code == tail then some result
  else none

def retire : RequestEnd.Decision :=
  RequestEndIL.execute ((RequestEndIL.decode RequestEndBytes.cil).getD false)

theorem retirement : RequestEnd.Exact retire := by
  obtain ⟨flag, decoded, valid⟩ := RequestEndIL.linked
  unfold retire
  rw [decoded]
  exact valid

-- For every combination the interpreted decision must be defined, even
-- on refusal. Buffered dispatch supplies complete=true through its pump.
theorem linked (closing complete draining tunnel connect selected : Bool) :
    execute ready (retire closing complete) draining tunnel connect selected =
      some (decide (Eligible closing complete draining tunnel connect selected)) := by
  cases closing <;> cases complete <;> cases draining <;> cases tunnel <;>
    cases connect <;> cases selected <;> decide

-- Assume the reader reports the exact encoded boundary. In any segmentation
-- that passes this gate the unread bytes are exactly the new protocol suffix.
theorem suffix (closing draining tunnel connect selected : Bool)
    (encoded protocol unread : List UInt8) (reads : List (List UInt8))
    (stream : reads.flatten ++ unread = encoded ++ protocol)
    (admitted : execute ready (retire closing (RequestEnd.boundary encoded reads))
      draining tunnel connect selected = some true) :
    unread = protocol := by
  rw [linked] at admitted
  have ok := of_decide_eq_true (Option.some.inj admitted)
  exact (RequestEnd.suffix retirement closing encoded protocol unread reads stream
    ((retirement _ _).mpr ⟨ok.1, ok.2.1⟩)).2

-- The altered helper still agrees on every open, completed upload.
theorem escapes (draining tunnel connect selected : Bool) :
    execute changed (retire false true) draining tunnel connect selected =
      execute ready (retire false true) draining tunnel connect selected := by
  cases draining <;> cases tunnel <;> cases connect <;> cases selected <;> decide

-- Any missing nonempty suffix, including just the final LF, separates them.
theorem missingEnd (seen missing : List UInt8) (reads : List (List UInt8))
    (consumed : reads.flatten = seen) (more : missing ≠ []) :
    let stop := retire false (RequestEnd.boundary (seen ++ missing) reads)
    execute ready stop false false false true = some false ∧
    execute changed stop false false false true = some true := by
  dsimp only
  rw [RequestEnd.unfinished retirement seen missing reads consumed more]
  decide

#print axioms linked
#print axioms suffix
#print axioms escapes
#print axioms missingEnd
end UpgradeAfterBody
