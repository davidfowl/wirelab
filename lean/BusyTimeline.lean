import Std

namespace BusyTimeline

-- #115. The Linux probe samples a monotonic nanosecond clock. IdleSlots
-- compares its floor in milliseconds. The queue check and slot identity
-- are separate observations. These lemmas assume no timestamp overflow.
abbrev eligible (stampMs scanMs : Nat) : Prop := stampMs + 100 ≤ scanMs

-- CompareExchange can retire only a stamp equal to the one selected.
-- A mark sampled at or after this scan cannot equal that old stamp.
-- The busy sentinel also differs from every nonnegative stamp.
theorem stale (stampMs scanMs currentMs : Nat)
    (he : eligible stampMs scanMs) (hl : scanMs ≤ currentMs) :
    currentMs ≠ stampMs := by
  unfold eligible at he
  omega

-- markedNs is the clock sample that produced the stamp, not a timestamp
-- logged after publication. decidedNs may be an upper bound on the CAS.
theorem elapsed (stampMs scanMs markedNs decidedNs : Nat)
    (hm : markedNs / 1000000 = stampMs) (hs : scanMs ≤ decidedNs / 1000000)
    (he : eligible stampMs scanMs) : markedNs + 99000000 < decidedNs := by
  unfold eligible at he
  omega

-- A 100 ms difference between whole milliseconds can be just 99 ms + 1 ns.
theorem tight :
    eligible (999999 / 1000000) (100000000 / 1000000) ∧
    100000000 - 999999 = 99000001 := by decide

-- If retirement explains an EOF at most 99 ms after the previous send,
-- the relevant idle mark must predate that send. This excludes an idle
-- wait begun after that reply, even when the reply itself took a long time.
theorem previousWait (markedNs decidedNs sentNs eofNs : Nat)
    (age : markedNs + 99000000 < decidedNs)
    (beforeEOF : decidedNs ≤ eofNs) (short : eofNs ≤ sentNs + 99000000) :
    markedNs < sentNs := by omega

-- The client sees two sends with a successful reply between them, then EOF.
-- Model only event order in whole milliseconds. Bytes already read can
-- reach the handler after a receive shutdown, before the next read sees EOF.
structure Client where
  send : Nat
  reply : Nat
  followUp : Nat
  eof : Nat

structure Server where
  read : Nat
  resume : Nat
  wrote : Nat
  close : Nat
  retirement : Option (Nat × Nat × Nat)  -- idle mark, scan, successful CAS

def consistent (c : Client) (s : Server) : Prop :=
  c.send ≤ s.read ∧ s.read ≤ s.resume ∧ s.resume ≤ s.wrote ∧
  s.wrote ≤ c.reply ∧ c.reply ≤ c.followUp ∧ c.followUp ≤ c.eof ∧
  s.wrote ≤ s.close ∧ s.close ≤ c.eof ∧
  match s.retirement with
  | none => True  -- close for another reason
  | some (mark, scan, cas) =>
    mark ≤ c.send ∧ eligible mark scan ∧ scan ≤ cas ∧ s.read ≤ cas ∧ cas ≤ s.resume

-- The same 56 ms between sends permits a retirement racing the previous
-- request and a close for another reason. These are event orders only.
theorem needServerEvents :
    ¬ ∃ retired : Client → Bool, ∀ c s, consistent c s →
      retired c = s.retirement.isSome := by
  rintro ⟨retired, classify⟩
  let c : Client := ⟨100, 120, 156, 159⟩
  have race : retired c = true :=
    classify c ⟨101, 104, 108, 121, some (0, 101, 102)⟩ (by simp [consistent, eligible, c])
  have other : retired c = false :=
    classify c ⟨101, 104, 108, 121, none⟩ (by simp [consistent, c])
  cases race.symm.trans other

#print axioms stale
#print axioms elapsed
#print axioms tight
#print axioms previousWait
#print axioms needServerEvents
end BusyTimeline
