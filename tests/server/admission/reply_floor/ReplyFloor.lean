import Std

namespace ReplyFloor

-- One waiting client, one occupied slot. Model only eligibility on a fresh
-- sweep. Signed arithmetic mirrors the C# cutoff, assuming no overflow.
def selected (stamp scan : Int) (replied : Bool) : Prop :=
  0 ≤ stamp ∧ stamp ≤ scan - 100 - (if replied then 200 else 0)

theorem age (stamp scan : Int) (replied : Bool) (idle : 0 ≤ stamp) :
    selected stamp scan replied ↔
      stamp + (if replied then 300 else 100) ≤ scan := by
  cases replied <;> simp [selected, idle] <;> omega

-- A first reply at zero, then n more every 150 ticks. Use the stamp
-- strictly before the poll so the watcher can run first on a tie.
def latest (n now : Nat) := 150 * min n ((now - 1) / 150)

-- Even a watcher that runs every 100 ticks cannot force admission while
-- these replies continue. If the stream stops, the first eligible poll
-- is the first one at or beyond the last reply plus the full 300 ticks.
theorem eligible (n now : Nat) :
    selected (latest n now) now true ↔ 150 * n + 300 ≤ now := by
  rw [age _ _ _ (by omega)]
  simp only [latest, ↓reduceIte]
  omega

-- This statement deliberately omits the separate quota on requests.
theorem floor_alone_has_no_uniform_bound (deadline : Nat) :
    ∃ n, ∀ now ≤ deadline, ¬ selected (latest n now) now true := by
  refine ⟨deadline, ?_⟩
  intro now h
  rw [eligible]
  omega

-- C# caps a connection at 100 requests. With the first reply at zero,
-- at most 98 additional replies allow another idle stamp. The 99th
-- follow-up instead closes after its response, outside this model.
theorem last_reusable (n : Nat) (reusable : 1 + n < 100) :
    selected (latest n 15000) 15000 true := by
  change selected (latest n 15000) ((15000 : Nat) : Int) true
  rw [eligible]
  omega

example : ¬ selected (latest 98 14900) 14900 true := by
  change ¬ selected (latest 98 14900) ((14900 : Nat) : Int) true
  rw [eligible]
  omega

-- The scripted listener sends seven follow-ups. Poll numbers start at 1.
example (poll : Nat) :
    selected (latest 7 (100 * poll)) ((100 * poll : Nat) : Int) true ↔ 14 ≤ poll := by
  rw [eligible]
  omega

example : selected 0 100 false := by simp [selected]

end ReplyFloor
