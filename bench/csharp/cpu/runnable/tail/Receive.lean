import Std

namespace Tail.Receive

-- Matched stamps at a common tick rate. The elapsed time to the first
-- positive Receive resumption is gap + x after removing the launch minimum.
-- One offset x applies to the whole launch. Write ends at the client's
-- return stamp. Neither interval identifies CPU time or kernel delivery.
def during (write elapsed : Int) := min write elapsed
def afterWrite (write elapsed : Int) := max 0 (elapsed - write)

theorem splitBounds (write gap x width : Int) (hw : 0 ≤ write) (hg : 0 ≤ gap)
    (lo : 0 ≤ x) (hi : x ≤ width) :
    let t := gap + x
    during write t + afterWrite write t = t ∧
    0 ≤ during write gap ∧ during write gap ≤ during write t ∧
    during write t ≤ during write (gap + width) ∧
    0 ≤ afterWrite write gap ∧ afterWrite write gap ≤ afterWrite write t ∧
    afterWrite write t ≤ afterWrite write (gap + width) := by
  dsimp only [during, afterWrite]
  omega

-- Place the send stamp at zero. Receive starts at t - read, which can
-- precede the send. Count only time inside Receive after Write returns.
theorem overlapBounds (read write gap x width : Int) (hr : 0 ≤ read)
    (lo : 0 ≤ x) (hi : x ≤ width) :
    let t := gap + x
    let overlap := max 0 (t - max write (t - read))
    overlap = min read (afterWrite write t) ∧
    0 ≤ overlap ∧ overlap ≤ read ∧ overlap ≤ afterWrite write t ∧
    min read (afterWrite write gap) ≤ overlap ∧
    overlap ≤ min read (afterWrite write (gap + width)) := by
  dsimp only [afterWrite]
  omega

-- Equality at either endpoint does not count as strictly earlier.
-- All possible early reads can occur together at the same offset zero.
theorem beforeReturn (write gap width : Int) (valid : 0 ≤ width) :
    ((∀ x, 0 ≤ x → x ≤ width → gap + x < write) ↔ gap + width < write) ∧
    ((∃ x, 0 ≤ x ∧ x ≤ width ∧ gap + x < write) ↔ gap < write) := by
  constructor
  · constructor
    · exact fun h => h width valid (by omega)
    · intro h x lo hi
      omega
  · constructor
    · rintro ⟨x, lo, hi, h⟩
      omega
    · exact fun h => ⟨0, by decide, valid, by omega⟩

-- The read can resume before the client observes Write returning.
example :
    let write : Int := 7
    let elapsed : Int := 5
    elapsed - write = -2 ∧ during write elapsed = 5 ∧ afterWrite write elapsed = 0 := by
  decide

end Tail.Receive
