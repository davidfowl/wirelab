import Std

namespace Timeline

-- One matched GET, in nanoseconds on a common monotonic clock. Marker
-- identity, attempt bounds and wave order are separate checks in replay.py.
structure Client where
  scheduled : Nat
  entered : Nat
  submitted : Nat
  header : Nat
  complete : Nat

structure Server where
  dispatch : Nat
  sending : Nat
  sent : Nat

def joined (c : Client) (s : Server) : Prop :=
  c.scheduled ≤ c.entered ∧ c.entered ≤ c.submitted ∧
  c.submitted ≤ c.header ∧ c.header ≤ c.complete ∧
  s.dispatch ≤ s.sending ∧ s.sending ≤ s.sent ∧
  c.entered ≤ s.dispatch ∧ s.sending ≤ c.header

def elapsed (c : Client) := c.complete - c.entered
def toDispatch (c : Client) (s : Server) := s.dispatch - c.entered
def toHeader (c : Client) (s : Server) := c.header - s.sending

-- Only the four intervals after write entry contribute to elapsed.
-- These identities apply per GET, before sorting or rounding.
theorem breakdown (c : Client) (s : Server) (h : joined c s) :
    toDispatch c s + (s.sending - s.dispatch) + toHeader c s +
        (c.complete - c.header) = elapsed c ∧
    (c.entered - c.scheduled) + elapsed c = c.complete - c.scheduled := by
  unfold joined at h
  unfold toDispatch toHeader elapsed
  omega

-- The return timestamp can follow the header. Clip that split at
-- the header, giving zero post-return wait when the reads win the race.
theorem afterReturn (c : Client) (s : Server) (h : joined c s) :
    min c.header s.sent - s.sending + (c.header - s.sent) = toHeader c s := by
  unfold joined at h
  unfold toHeader
  omega

-- Fix every client observation and even the server's final timestamp.
-- Any positive delay can shift from before dispatch to after send entry.
theorem indistinguishable (delay : Nat) (positive : 0 < delay) :
    let c : Client := ⟨0, 1, 3, delay + 4, delay + 5⟩
    let a : Server := ⟨delay + 2, delay + 3, delay + 6⟩
    let b : Server := ⟨2, 3, delay + 6⟩
    joined c a ∧ joined c b ∧ elapsed c = delay + 4 ∧
    toDispatch c a = delay + 1 ∧ toHeader c a = 1 ∧
    toDispatch c b = 1 ∧ toHeader c b = delay + 1 ∧
    toDispatch c a ≠ toDispatch c b := by
  simp only [joined, elapsed, toDispatch, toHeader]
  repeat' apply And.intro
  all_goals first | trivial | omega

-- The worker can dispatch before the client's write returns and sample
-- the send return after the client has already verified the response.
theorem overlappingReturns :
    let c : Client := ⟨0, 1, 3, 5, 6⟩
    let s : Server := ⟨2, 4, 7⟩
    joined c s ∧ s.dispatch < c.submitted ∧ c.complete < s.sent := by
  unfold joined
  decide

#print axioms breakdown
#print axioms afterReturn
#print axioms indistinguishable
#print axioms overlappingReturns

-- The parent can wait for the upload writers before signaling the
-- helper. That wait stays visible even if the GET itself is fast.
theorem parentClock (c : Client) (s : Server) (h : joined c s)
    (trigger release received : Nat)
    (hr : trigger ≤ release) (hs : release ≤ received) (hc : received ≤ c.scheduled) :
    (release - trigger) + (received - release) + (c.scheduled - received) +
      (c.entered - c.scheduled) + elapsed c = c.complete - trigger ∧
    elapsed c ≤ c.complete - trigger := by
  unfold joined at h
  unfold elapsed
  omega

-- Intersection with a burst of six uploads does not imply the GET
-- encountered all six. One example works for arbitrarily late last starts.
theorem earlyCompletion (delay : Nat) :
    let firstStart := 1
    let lastStart := delay + 5
    let firstFinish := lastStart + 1
    let enter := 2
    let finish := 4
    max enter firstStart < min finish firstFinish ∧ finish < lastStart := by
  simp only
  omega

#print axioms parentClock
#print axioms earlyCompletion

-- Instantiate once per joined GET and each of the six pause records.
-- Paused means the client has withheld the final payload byte. The
-- server may still be reading earlier bytes when the GET is written.
theorem heldThrough (c : Client) (s : Server) (h : joined c s)
    (paused release received resumed : Nat)
    (hp : paused ≤ release) (hr : release ≤ received)
    (hc : received ≤ c.scheduled) (hf : c.complete ≤ resumed) :
    paused ≤ c.entered ∧ paused ≤ s.dispatch ∧ s.sending ≤ resumed ∧
    c.complete ≤ resumed ∧ elapsed c ≤ resumed - paused := by
  unfold joined at h
  unfold elapsed
  omega

#print axioms heldThrough
end Timeline
