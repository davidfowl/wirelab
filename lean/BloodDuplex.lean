import DuplexResponse
import BloodDuplexInputs

namespace BloodDuplex
open DuplexResponse BloodDuplexInputs

-- Any unknown result fails the check, including on a refusal path.
def evaluate (code : BloodServerIR.Graph) (done readOk writeOk produced : Bool) : Option Bool :=
  BloodServerIR.run code 64 0 (fun i => [done, readOk, writeOk, produced][i]?)

theorem decoded (done r w p : Bool) :
    evaluate gate done r w p = some (done && r && w && p) := by
  cases done <;> cases r <;> cases w <;> cases p <;> decide

-- The terminal rule observes whether all owners joined successfully.
-- The ordering of simultaneous errors here does not classify server metrics.
def retired (r w p : Bool) : Retirement :=
  if !r then .readerFailed else if !w then .writerFailed
  else if !p then .producerFailed else .joined

def ended (c : Cursor) (es : List Event) := complete ((inputs es).foldl advance c)

-- Assume the actual completion bit equals ended and every failed event
-- has latched at least one failure flag when the caller invokes the gate.
theorem linked (c : Cursor) (es : List Event) (r w p : Bool)
    (latched : .failed ∈ es → (r && w && p) = false) :
    evaluate gate (ended c es) r w p = some (run c (retired r w p) es).sendEnd := by
  rw [decoded]
  induction es generalizing c with
  | nil =>
    cases r <;> cases w <;> cases p <;> simp [ended, inputs, retired, run]
  | cons event es ih =>
    have prior : .failed ∈ es → (r && w && p) = false :=
      fun h => latched (List.mem_cons_of_mem _ h)
    cases event with
    | failed =>
      have bad := latched (by simp)
      rw [Bool.and_assoc] at bad
      simp [run, Bool.and_assoc, bad]
    | read part =>
      simpa [ended, inputs, run] using ih (advance c part) prior
    | sent =>
      simpa [ended, inputs, run] using ih c prior

theorem terminal (c : Cursor) (es : List Event) (r w p : Bool)
    (latched : .failed ∈ es → (r && w && p) = false) :
    evaluate gate (ended c es) r w p = some true ↔
      Framed c (inputs es) ∧ r = true ∧ w = true ∧ p = true ∧ .failed ∉ es := by
  rw [linked c es r w p latched, Option.some.injEq, DuplexResponse.terminal]
  cases r <;> cases w <;> cases p <;> simp [retired]

-- Redirect both branches of the completion test to the true edge.
theorem escapes (r w p : Bool) :
    evaluate changed true r w p = evaluate gate true r w p := by
  cases r <;> cases w <;> cases p <;> decide

-- Every missing suffix matters, even if the producer reports success.
-- For example, a zero chunk with a trailer still owes the final blank line.
theorem premature (c : Cursor) (es : List Event) (clean : .failed ∉ es)
    (missing : ¬Framed c (inputs es)) :
    evaluate gate (ended c es) true true true = some false ∧
    evaluate changed (ended c es) true true true = some true := by
  have no := terminal c es true true true (fun h => (clean h).elim)
  cases done : ended c es
  · decide
  · rw [done, decoded] at no
    exact (missing (no.mp rfl).1).elim

#print axioms decoded
#print axioms linked
#print axioms terminal
#print axioms escapes
#print axioms premature
end BloodDuplex
