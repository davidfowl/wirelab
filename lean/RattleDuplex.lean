import DuplexResponse
import RattleDuplexInputs

-- The native Rattle server sends the last chunk of a duplex reply only if
-- its duplex_end contract allows it. evidence/check-rattle-duplex-rule.py
-- translates the contract to finishSpec, and to weakSpec without the
-- clause for an upload that was not read to its end.
namespace RattleDuplex
open DuplexResponse

theorem decided (done r w p : Bool) (result : Nat) :
    finishSpec done r w p result ↔ result = if done && r && w && p then 1 else 0 := by
  cases done <;> cases r <;> cases w <;> cases p <;> simp [finishSpec]

def retired (r w p : Bool) : Retirement :=
  if !r then .readerFailed else if !w then .writerFailed
  else if !p then .producerFailed else .joined

def ended (c : Cursor) (es : List Event) := complete ((inputs es).foldl advance c)

-- Assume the completion bit the caller passes equals ended, and that every
-- failed event left at least one of the other three inputs false.
theorem linked (c : Cursor) (es : List Event) (r w p : Bool)
    (latched : .failed ∈ es → (r && w && p) = false) :
    (ended c es && r && w && p) = (run c (retired r w p) es).sendEnd := by
  induction es generalizing c with
  | nil => cases r <;> cases w <;> cases p <;> simp [ended, inputs, retired, run]
  | cons event es ih =>
    have prior : .failed ∈ es → (r && w && p) = false :=
      fun h => latched (List.mem_cons_of_mem _ h)
    cases event with
    | failed =>
      have bad := latched (by simp)
      rw [Bool.and_assoc] at bad
      simp [run, Bool.and_assoc, bad]
    | read part => simpa [ended, inputs, run] using ih (advance c part) prior
    | sent => simpa [ended, inputs, run] using ih c prior

-- The contract gives the last chunk exactly to a reply whose whole request
-- was framed and read, with no failure in either direction.
theorem terminal (c : Cursor) (es : List Event) (r w p : Bool)
    (latched : .failed ∈ es → (r && w && p) = false) :
    finishSpec (ended c es) r w p 1 ↔
      Framed c (inputs es) ∧ r = true ∧ w = true ∧ p = true ∧ .failed ∉ es := by
  rw [decided, linked c es r w p latched]
  have rule := DuplexResponse.terminal c (retired r w p) es
  cases send : (run c (retired r w p) es).sendEnd <;> rw [send] at rule <;>
    cases r <;> cases w <;> cases p <;> simp_all [retired]

-- A complete upload cannot tell the weaker contract from the real one.
theorem escapes (r w p : Bool) (result : Nat) :
    weakSpec true r w p result ↔ finishSpec true r w p result := by
  cases r <;> cases w <;> cases p <;> simp [weakSpec, finishSpec]

-- An unfinished one can. The weaker contract allows the last chunk while
-- bytes of the request are still owed.
theorem premature (c : Cursor) (es : List Event) (clean : .failed ∉ es)
    (missing : ¬Framed c (inputs es)) :
    weakSpec (ended c es) true true true 1 ∧ ¬finishSpec (ended c es) true true true 1 := by
  have no := terminal c es true true true (fun h => (clean h).elim)
  refine ⟨?_, fun yes => missing (no.mp yes).1⟩
  cases done : ended c es
  · simp [weakSpec]
  · exact (missing (no.mp (by rw [done, decided]; rfl)).1).elim

#print axioms decided
#print axioms linked
#print axioms terminal
#print axioms escapes
#print axioms premature
end RattleDuplex
