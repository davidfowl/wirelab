import RequestEnd
import UpgradeRule
import RetireClauses
import ReadyClauses
import WeakClauses

namespace RattleUpgradeAfterBody

-- Rattle checks each helper separately. Assume the caller supplies the reader's
-- completion flag and folds shutdown into the close flag before server_ready.
def composed (closing complete draining tunnel connect selected : Bool) (result : Nat) : Prop :=
  ∃ retired, retireSpec closing complete retired ∧
    readySpec (retired != 0 || draining) tunnel connect selected result

theorem retirement (closing complete : Bool) (retired : Nat) :
    retireSpec closing complete retired ↔
      retired = if RequestEnd.policy closing complete then 1 else 0 := by
  cases closing <;> cases complete <;> simp [retireSpec, RequestEnd.policy]

-- Every combination determines one answer, including the positive cases.
-- Quantifying over Nat also excludes any other return code.
theorem linked (closing complete draining tunnel connect selected : Bool) (result : Nat) :
    composed closing complete draining tunnel connect selected result ↔
      result = if UpgradeRule.Eligible closing complete draining tunnel connect selected then 1 else 0 := by
  simp only [composed, retirement, exists_eq_left']
  cases closing <;> cases complete <;> cases draining <;> cases tunnel <;>
    cases connect <;> cases selected <;> simp [readySpec, RequestEnd.policy, UpgradeRule.Eligible]

-- RFC 9112 §§6.3 and 7.1. The encoded request includes any trailers and
-- the final blank line. Assume the reader reports this exact boundary.
theorem suffix (closing draining tunnel connect selected : Bool)
    (encoded protocol unread : List UInt8) (reads : List (List UInt8))
    (stream : reads.flatten ++ unread = encoded ++ protocol)
    (admitted : composed closing (RequestEnd.boundary encoded reads) draining tunnel connect selected 1) :
    unread = protocol := by
  rw [linked] at admitted
  split at admitted
  · rename_i ok
    exact (RequestEnd.suffix RequestEnd.exact closing encoded protocol unread reads stream
      ((RequestEnd.exact _ _).mpr ⟨ok.1, ok.2.1⟩)).2
  · contradiction

-- Delete the closing rejection. A helper that always takes the open path
-- now satisfies every remaining clause, even when the caller requests close.
theorem ignoringClose (closing tunnel connect selected : Bool) (result : Nat)
    (openPath : readySpec false tunnel connect selected result) :
    weakSpec closing tunnel connect selected result := by
  cases closing <;> cases tunnel <;> cases connect <;> cases selected <;>
    simp_all [readySpec, weakSpec]

theorem missingEnd (seen missing : List UInt8) (reads : List (List UInt8))
    (consumed : reads.flatten = seen) (more : missing ≠ []) :
    let stop := RequestEnd.policy false (RequestEnd.boundary (seen ++ missing) reads)
    readySpec stop false false true 0 ∧ ¬ readySpec stop false false true 1 ∧
      weakSpec stop false false true 0 ∧ weakSpec stop false false true 1 := by
  dsimp only
  rw [RequestEnd.unfinished RequestEnd.exact seen missing reads consumed more]
  simp [readySpec, weakSpec]

#print axioms retirement
#print axioms linked
#print axioms suffix
#print axioms ignoringClose
#print axioms missingEnd
end RattleUpgradeAfterBody
