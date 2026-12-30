import Std

/-!
# Can a hot CPU prevent every useful GET? (#444)

The unit is one microsecond on a monotonic clock. A turn starts when a
valid ordinary GET becomes due. Within one slot turns are sequential.
Each turn samples memory at HTTP admission, then CPU once at entry to
the callback. The modes are inputs. Overload.lean covers the publisher
transitions, including missing readings and recovery.

Assume no disconnect, cancellation, shutdown or clock failure. The handler
produces the intended 200 and the reader checks its bytes if given enough
time. Bounds on dispatch (including any reconnect and queue wait), timer
overshoot, work and delivery are assumptions about fair scheduling, available
resources and both endpoints. They are not properties of the runtime proved
here. A slot history need not belong to the same peer after a close.
-/
namespace Service

inductive Mode where
  | normal | drain | refuse
  deriving DecidableEq

def delayUs : Mode → Nat
  | .normal => 0
  | .drain => 2000
  | .refuse => 8000

theorem delayBound (cpu : Mode) : delayUs cpu ≤ 8000 := by
  cases cpu <;> decide

structure Turn where
  hardPermit : Bool
  memory : Mode
  cpu : Mode
  dispatch : Nat
  overshoot : Nat
  work : Nat
  delivery : Nat

inductive Decision where
  | reject
  | serve (delay : Nat) (close : Bool)
  deriving DecidableEq

-- One owned slot, no secondary queue. No subsequent observation can
-- restart the timer or revoke a grant in this model.
def pace (t : Turn) : Decision :=
  if !t.hardPermit || t.memory == .refuse then .reject
  else .serve (delayUs t.cpu) (t.memory == .drain)

def eligible (t : Turn) : Prop :=
  t.hardPermit = true ∧ t.memory ≠ .refuse

theorem admission (t : Turn) : pace t ≠ .reject ↔ eligible t := by
  simp [pace, eligible]

theorem drainCloses (t : Turn) (allowed : t.hardPermit = true) (drain : t.memory = .drain) :
    pace t = .serve (delayUs t.cpu) true := by
  simp [pace, allowed, drain]

structure Bounds where
  dispatch : Nat
  overshoot : Nat
  work : Nat
  delivery : Nat

def within (t : Turn) (b : Bounds) : Prop :=
  t.dispatch ≤ b.dispatch ∧ t.overshoot ≤ b.overshoot ∧
  t.work ≤ b.work ∧ t.delivery ≤ b.delivery

def worst (b : Bounds) : Nat :=
  b.dispatch + 8000 + b.overshoot + b.work + b.delivery

-- A rejected request earns no service credit even if its 503 was fast.
def useful (policy : Turn → Decision) (deadline : Nat) (t : Turn) : Bool :=
  match policy t with
  | .reject => false
  | .serve delay _ =>
    decide (t.dispatch + delay + t.overshoot + t.work + t.delivery < deadline)

def completed (policy : Turn → Decision) (deadline : Nat) (ts : List Turn) : Nat :=
  ts.countP (useful policy deadline)

-- Every finite prefix of any one slot, under arbitrary CPU readings.
-- This needs no cool interval, and the bound counts actual delivery.
theorem slotProgress (b : Bounds) (deadline : Nat) (margin : worst b < deadline)
    (ts : List Turn) (ready : ∀ t ∈ ts, eligible t ∧ within t b) :
    completed pace deadline ts = ts.length := by
  unfold completed
  induction ts with
  | nil => rfl
  | cons t ts ih =>
    obtain ⟨⟨permit, mem⟩, bounds⟩ := ready t (by simp)
    have delay := delayBound t.cpu
    unfold within at bounds
    unfold worst at margin
    have done : useful pace deadline t = true := by
      simp [useful, pace, permit, mem]
      omega
    rw [List.countP_cons, ih (fun s hs => ready s (by simp [hs]))]
    simp [done]

-- A turn at every opportunity is compatible with no useful service.
theorem allRejected (policy : Turn → Decision) (deadline : Nat) (ts : List Turn)
    (refused : ∀ t ∈ ts, policy t = .reject) :
    completed policy deadline ts = 0 := by
  unfold completed
  induction ts with
  | nil => rfl
  | cons t ts ih =>
    rw [List.countP_cons, ih (fun s hs => refused s (by simp [hs]))]
    simp [useful, refused t (by simp)]

-- At a fresh CPU sample of at least 950, eitherRefuses in Overload.lean
-- puts the combined policy in refusal. Assume every decision sees such a
-- reading. Give both policies the same arbitrary number of eligible turns,
-- even granting instant reconnects, an idle handler and a willing reader.
theorem contrast (n : Nat) (closing : Turn → Decision)
    (rejectHot : ∀ t, t.cpu = .refuse → closing t = .reject) :
    let turns := List.replicate n (Turn.mk true .normal .refuse 0 0 0 0)
    completed pace 1000000 turns = n ∧ completed closing 1000000 turns = 0 := by
  dsimp
  constructor
  · rw [slotProgress ⟨0, 0, 0, 0⟩ _ (by decide), List.length_replicate]
    intro t member
    obtain ⟨_, rfl⟩ := List.mem_replicate.mp member
    simp [eligible, within]
  · apply allRejected
    intro t member
    obtain ⟨_, rfl⟩ := List.mem_replicate.mp member
    exact rejectHot _ rfl

-- Count only turns whose entire waits fall inside the horizon. Each
-- successful turn under continuous CPU refusal consumes at least 8 ms
-- of its own slot. Concurrent waits in distinct slots may overlap.
def waitingUs (t : Turn) : Nat :=
  match pace t with
  | .reject => 0
  | .serve delay _ => delay + t.overshoot

theorem hotSlot (deadline : Nat) (ts : List Turn)
    (hot : ∀ t ∈ ts, t.cpu = .refuse) :
    8000 * completed pace deadline ts ≤ (ts.map waitingUs).sum := by
  unfold completed
  induction ts with
  | nil => simp
  | cons t ts ih =>
    specialize ih (fun s hs => hot s (by simp [hs]))
    have cost : 8000 * (if useful pace deadline t then 1 else 0) ≤ waitingUs t := by
      cases permit : t.hardPermit <;> cases mem : t.memory <;>
        simp [useful, waitingUs, pace, permit, mem, hot t (by simp), delayUs] <;>
        split <;> omega
    rw [List.countP_cons, List.map_cons, List.sum_cons, Nat.mul_add]
    omega

theorem hotCapacity (deadline horizon : Nat) (slots : List (List Turn))
    (hot : ∀ ts ∈ slots, ∀ t ∈ ts, t.cpu = .refuse)
    (capacity : ∀ ts ∈ slots, (ts.map waitingUs).sum ≤ horizon) :
    8000 * (slots.map (completed pace deadline)).sum ≤ slots.length * horizon := by
  induction slots with
  | nil => simp
  | cons ts rest ih =>
    specialize ih (fun us hu => hot us (by simp [hu])) (fun us hu => capacity us (by simp [hu]))
    have one := Nat.le_trans (hotSlot deadline ts (hot ts (by simp))) (capacity ts (by simp))
    rw [List.map_cons, List.sum_cons, List.length_cons, Nat.succ_mul rest.length horizon, Nat.mul_add]
    omega

end Service
