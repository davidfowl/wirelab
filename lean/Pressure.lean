import Std

namespace Pressure

-- The slow client has stopped taking bytes. A distinct slot is available.
-- Count only work on the two connections until the independent reply.
structure State where
  queued : Nat
  remaining : Nat

-- Total slow work, remaining transport capacity at entry, current state.
abbrev Gate := Nat → Nat → State → Bool

inductive Step (gate : Gate) (size window : Nat) (s : State) : State → Prop where
  | send (data : s.queued < size) (room : s.queued < window) :
      Step gate size window s {s with queued := s.queued + 1}
  | serve (pending : 0 < s.remaining) (allowed : gate size window s = true) :
      Step gate size window s {s with remaining := s.remaining - 1}

def Valid (size window : Nat) (s : State) : Prop :=
  s.queued ≤ min size window

-- The scheduler can favor the slow writer while it can still move.
-- At exhaustion there must be a way to serve the independent connection.
def Open (gate : Gate) : Prop :=
  ∀ size window remaining, 0 < remaining →
    gate size window ⟨min size window, remaining⟩ = true

theorem enabledIff (gate : Gate) :
    Open gate ↔ ∀ size window s, Valid size window s → 0 < s.remaining →
      ∃ t, Step gate size window s t := by
  constructor
  · intro h size window s valid pending
    unfold Valid at valid
    by_cases full : s.queued = min size window
    · have ok := h size window s.remaining pending
      rw [← full] at ok
      exact ⟨_, .serve pending ok⟩
    · exact ⟨_, .send (by omega) (by omega)⟩
  · intro h size window remaining pending
    obtain ⟨_, action⟩ := h size window ⟨min size window, remaining⟩ (by exact Nat.le_refl _) pending
    cases action with
    | send data room => simp only at data room; omega
    | serve _ allowed => exact allowed

def cost (size window : Nat) (s : State) :=
  min size window - s.queued + s.remaining

theorem decreases {gate size window s t} (valid : Valid size window s)
    (action : Step gate size window s t) :
    Valid size window t ∧ cost size window t + 1 = cost size window s := by
  cases action <;> simp [Valid, cost] at * <;> omega

-- No stuttering counted. The scheduler must perform enabled work, and
-- this single observation interval has no third connection or retries.
theorem progress {gate : Gate} (h : Open gate) (size window : Nat)
    (trace : Nat → State) (valid : Valid size window (trace 0))
    (work : ∀ i, (∃ t, Step gate size window (trace i) t) → 0 < (trace i).remaining →
      Step gate size window (trace i) (trace (i+1))) :
    ∃ i, i ≤ cost size window (trace 0) ∧ (trace i).remaining = 0 := by
  apply Classical.byContradiction
  intro never
  have pending (i : Nat) (le : i ≤ cost size window (trace 0)) : 0 < (trace i).remaining :=
    Nat.pos_of_ne_zero (fun finish => never ⟨i,le,finish⟩)
  have bound (i : Nat) (le : i ≤ cost size window (trace 0)) :
      Valid size window (trace i) ∧ cost size window (trace i) + i = cost size window (trace 0) := by
    induction i with
    | zero => exact ⟨valid, rfl⟩
    | succ i ih =>
      obtain ⟨v, eq⟩ := ih (by omega)
      have p := pending i (by omega)
      obtain ⟨v', dec⟩ := decreases v (work i ((enabledIff gate).mp h _ _ _ v p) p)
      exact ⟨v', by omega⟩
  let n := cost size window (trace 0)
  have zero := (bound n (by omega)).2
  have p := pending n (by omega)
  unfold cost at zero
  unfold n cost at *
  omega

-- Serial dispatch requires the entire slow payload to be queued first.
def serial (size _ : Nat) (s : State) := decide (s.queued = size)

theorem stalled (size window remaining : Nat) (blocked : window < size)
    (pending : 0 < remaining) :
    0 < remaining ∧ Valid size window ⟨window, remaining⟩ ∧
      ¬∃ t, Step serial size window ⟨window, remaining⟩ t := by
  refine ⟨pending, by simp [Valid]; omega, ?_⟩
  rintro ⟨_, step⟩
  cases step <;> simp [serial] at * <;> omega

end Pressure
#print axioms Pressure.enabledIff
#print axioms Pressure.progress
#print axioms Pressure.stalled

namespace Pressure.Recovery

-- Each list position is one listener slot. Closing a paused reader leaves
-- the worker responsible for teardown. Only release permits a new admission.
inductive Slot where
  | paused | closed | free | active
  deriving DecidableEq

-- A finite prefix of one recovery interval. The counters are closes,
-- releases and new admissions, in arbitrary order across distinct slots.
inductive Run : List Slot → Nat → Nat → Nat → List Slot → Prop where
  | stop (s) : Run s 0 0 0 s
  | close {l r c f a t} : Run (l ++ .closed :: r) c f a t →
      Run (l ++ .paused :: r) (c + 1) f a t
  | release {l r c f a t} : Run (l ++ .free :: r) c f a t →
      Run (l ++ .closed :: r) c (f + 1) a t
  | admit {l r c f a t} : Run (l ++ .active :: r) c f a t →
      Run (l ++ .free :: r) c f (a + 1) t

theorem prefixCounts {s c f a t} (run : Run s c f a t) :
    t.count .closed + f = s.count .closed + c ∧
    t.count .free + a = s.count .free + f ∧
    t.count .active = s.count .active + a ∧
    t.count .paused + c = s.count .paused := by
  induction run <;> simp [List.count_cons] at * <;> omega

def reuse : Slot → Slot
  | .free | .closed => .active
  | slot => slot

-- A constructive schedule, assuming waiting clients and successful cleanup.
-- Existing active and still-paused connections keep their exact positions.
theorem refill (s : List Slot) :
    Run s 0 (s.count .closed) (s.count .free + s.count .closed) (s.map reuse) := by
  suffices ∀ l : List Slot, Run (l ++ s) 0 (s.count .closed)
      (s.count .free + s.count .closed) (l ++ s.map reuse) by simpa using this []
  induction s with
  | nil => intro l; simpa using Run.stop l
  | cons x xs ih =>
    intro l
    have advance (slot : Slot) : Run (l ++ slot :: xs) 0 (xs.count .closed)
        (xs.count .free + xs.count .closed) (l ++ slot :: xs.map reuse) := by
      simpa [List.append_assoc] using ih (l ++ [slot])
    cases x <;> simp [List.count_cons, reuse, Nat.add_assoc]
    · exact advance .paused
    · exact .release (.admit (advance .active))
    · rw [← Nat.add_assoc, Nat.add_right_comm]
      exact .admit (advance .active)
    · exact advance .active

-- A full listener can close a peer and still admit nobody if it skips release.
theorem stuck (others : List Slot) (full : others.count .free = 0) :
    Run (.paused :: others) 1 0 0 (.closed :: others) ∧
    ¬ ∃ c a t, Run (.closed :: others) c 0 (a + 1) t := by
  refine ⟨Run.close (l := []) (.stop _), ?_⟩
  rintro ⟨c, a, t, run⟩
  have h := (prefixCounts run).2.1
  simp [List.count_cons, full] at h

theorem noDoubleRelease {s c f a t} (run : Run s c f a t) :
    f ≤ s.count .closed + c := by
  have h := (prefixCounts run).1
  omega

end Pressure.Recovery
#print axioms Pressure.Recovery.prefixCounts
#print axioms Pressure.Recovery.refill
#print axioms Pressure.Recovery.stuck
#print axioms Pressure.Recovery.noDoubleRelease

namespace Pressure.Startup

-- Rattle's shared start_workers gate (phase.rs). Each
-- outcome is one attempted child launch. Assume mutex exclusion and runnable
-- children. Admission means entering the worker callback, not taking a socket.
-- Join means the handle returned, without a claim about Linux task retirement.
-- The model excludes panics, compiler behavior and subsequent shutdown.
inductive Listener where
  | ordinary | graceful | legacy
  deriving DecidableEq

-- Both library listeners launch all workers. The protocol fixture still
-- uses the earlier caller-as-worker convention (fixture_server.rs).
def childCount (mode : Listener) (workers : Nat) :=
  if mode = .legacy then workers - 1 else workers

inductive Event where
  | spawn | unlock (ready : Bool) | admit | keepRoom | monitor | join | reportError
  deriving DecidableEq

open Event

-- Entry to the caller callback only. Opening the room can still fail.
def caller : Listener → Event
  | .ordinary => keepRoom  -- lib.rs, Server::listen
  | .graceful => monitor   -- shutdown.rs
  | .legacy => admit

-- Children are indistinguishable. Only after unlock can each read the
-- published flag and either enter accept or exit so the scope can join it.
def wake (ready : Bool) (children : Nat) :=
  List.replicate children (if ready then admit else join)

-- early models setting the flag after a single successful spawn instead of
-- waiting for the loop to finish. The guard is held throughout the loop.
-- Record the caller first after successful unlock as a convention. It can
-- actually race with any worker, but all observe the same published value.
def launch (mode : Listener) (early ready : Bool) (children : Nat) : List Bool → List Event
  | true :: rest => spawn :: launch mode early early (children + 1) rest
  | false :: _ =>
    let events := wake ready children
    unlock ready :: (events ++ if events.count join = children then [reportError] else [])
  | [] => unlock true :: caller mode :: wake true children

private theorem launched (mode : Listener) (early : Bool) (n k : Nat) (rest : List Bool) :
    launch mode early early n (List.replicate k true ++ rest) =
      List.replicate k spawn ++ launch mode early early (n + k) rest := by
  induction k generalizing n with
  | zero => simp
  | succ k ih =>
    simp only [List.replicate_succ, List.cons_append, launch, ih]
    rw [show n + 1 + k = n + (k + 1) by omega]

-- The first failure stops the loop. No admit appears, and the caller sees
-- the error only after all k previously spawned children have been joined.
theorem failedLaunch (mode : Listener) (k : Nat) (unused : List Bool) :
    launch mode false false 0 (List.replicate k true ++ false :: unused) =
      List.replicate k spawn ++ unlock false :: (List.replicate k join ++ [reportError]) := by
  simp [launched, launch, wake]

-- State the required launches and caller role independently of childCount
-- and caller. All modes admit exactly the configured number of workers.
theorem allReady (mode : Listener) (workers : Nat) (positive : 0 < workers) :
    launch mode false false 0 (List.replicate (childCount mode workers) true) =
      (match mode with
       | .ordinary => List.replicate workers spawn ++ [unlock true, keepRoom]
       | .graceful => List.replicate workers spawn ++ [unlock true, monitor]
       | .legacy => List.replicate (workers - 1) spawn ++ [unlock true]) ++
      List.replicate workers admit := by
  cases workers with
  | zero => omega
  | succ k =>
    have h := launched mode false 0 (childCount mode (k + 1)) []
    cases mode <;> simpa [childCount, caller, launch, wake, List.replicate_succ] using h

-- With early readiness, failure after any positive number of successes
-- admits those children. With no external stop, the accept loops keep
-- running, so the scope cannot finish joining them or return the error.
theorem earlyReadyStalls (mode : Listener) (k : Nat) (unused : List Bool) :
    launch mode true false 0 (true :: (List.replicate k true ++ false :: unused)) =
      List.replicate (k + 1) spawn ++ unlock true :: List.replicate (k + 1) admit := by
  rw [launch, launched]
  simp [launch, wake, List.count_replicate, Nat.add_comm 1 k, List.replicate_succ]

end Pressure.Startup
#print axioms Pressure.Startup.failedLaunch
#print axioms Pressure.Startup.allReady
#print axioms Pressure.Startup.earlyReadyStalls
