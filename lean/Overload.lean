import Std

-- #437. Inputs are independent sampling intervals. The host must detect
-- stale or missing data and supply an out-of-range reading in its place.
namespace Overload

structure Policy where
  low : Nat
  drain : Nat
  refuse : Nat
  required : Nat

abbrev Policy.valid (p : Policy) : Prop :=
  p.low < p.drain ∧ p.drain < p.refuse ∧ p.refuse ≤ 1000 ∧
  1 ≤ p.required ∧ p.required ≤ 65535

inductive Mode where
  | normal | drain | refuse
  deriving DecidableEq

@[ext] structure State where
  mode : Mode
  streak : Nat

def initial : State := ⟨.normal, 0⟩

abbrev State.valid (s : State) (p : Policy) : Prop :=
  s.streak < p.required ∧ (s.mode = .normal → s.streak = 0)

structure Sample where
  cpu : Nat
  memory : Nat

def pressure (x : Sample) := max x.cpu x.memory

def step (p : Policy) (s : State) (x : Sample) : State :=
  let level := pressure x
  if level > 1000 then initial
  else if level ≥ p.refuse then ⟨.refuse, 0⟩
  else if level ≥ p.drain ∧ s.mode = .normal then ⟨.drain, 0⟩
  else if level > p.low then ⟨s.mode, 0⟩
  else if s.mode = .normal ∨ s.streak + 1 ≥ p.required then initial
  else ⟨s.mode, s.streak + 1⟩

variable {p : Policy} {s : State} {x : Sample}

theorem stepValid (hp : p.valid) (s : State) (x : Sample) :
    (step p s x).valid p := by
  unfold Policy.valid at hp
  unfold step
  dsimp
  repeat' split
  all_goals simp [State.valid, initial]
  all_goals try omega
  rename_i noReset
  exact ⟨Nat.lt_of_not_ge (fun h => noReset (.inr h)), fun h => noReset (.inl h)⟩

theorem fallback (bad : x.cpu > 1000 ∨ x.memory > 1000) (p : Policy) (s : State) :
    step p s x = initial := by
  have h : pressure x > 1000 := by unfold pressure; omega
  simp [step, h]

theorem eitherRefuses (ok : pressure x ≤ 1000) (high : x.cpu ≥ p.refuse ∨ x.memory ≥ p.refuse)
    (s : State) : step p s x = ⟨.refuse, 0⟩ := by
  have h : pressure x ≥ p.refuse := by unfold pressure; omega
  simp [step, h, Nat.not_lt.mpr ok]

theorem drainBand (hp : p.valid) (entry : p.drain ≤ pressure x)
    (below : pressure x < p.refuse) (s : State) :
    step p s x = ⟨if s.mode = .refuse then .refuse else .drain, 0⟩ := by
  unfold Policy.valid at hp
  cases h : s.mode <;>
    simp [step, h, entry, show ¬ pressure x > 1000 by omega,
      show pressure x > p.low by omega, Nat.not_le.mpr below]

-- Any reading above low breaks the streak. A warm reading cannot
-- reduce a refusal to a drain, nor a drain to ordinary operation.
theorem warm (ok : pressure x ≤ 1000) (hot : pressure x > p.low) (s : State) :
    (step p s x).streak = 0 ∧
    (s.mode = .refuse → (step p s x).mode = .refuse) ∧
    ((step p s x).mode = .normal → s.mode = .normal ∧ pressure x < p.drain) := by
  simp only [step, hot, Nat.not_lt.mpr ok, if_false, if_true]
  split
  · simp
  · split
    · simp_all
    · rename_i below
      refine ⟨rfl, id, ?_⟩
      intro hm
      exact ⟨hm, Nat.lt_of_not_ge (fun h => below ⟨h, hm⟩)⟩

-- Exact recovery bound. With no gaps in sampling, a non-normal state
-- persists until the Nth consecutive cool interval, then stays normal.
-- The theorem counts intervals, without assuming a wall-clock period.
theorem coolRun (hp : p.valid) (xs : List Sample)
    (cool : ∀ a ∈ xs, pressure a ≤ p.low) (s : State) (hs : s.valid p) :
    xs.foldl (step p) s =
      if s.mode = .normal ∨ s.streak + xs.length ≥ p.required then initial
      else ⟨s.mode, s.streak + xs.length⟩ := by
  unfold Policy.valid at hp
  induction xs generalizing s with
  | nil =>
    simp only [List.length_nil, List.foldl_nil, Nat.add_zero]
    obtain ⟨h, hn⟩ := hs
    split
    · rename_i hm
      have hm : s.mode = .normal := hm.resolve_right (by omega)
      exact State.ext hm (hn hm)
    · rfl
  | cons a xs ih =>
    have ha := cool a (by simp)
    have next : step p s a = if s.mode = .normal ∨ s.streak + 1 ≥ p.required
        then initial else ⟨s.mode, s.streak + 1⟩ := by
      simp [step, show ¬ pressure a > 1000 by omega,
        show ¬ pressure a ≥ p.refuse by omega, show ¬ pressure a ≥ p.drain by omega,
        Nat.not_lt.mpr ha]
    rw [List.foldl_cons, ih (fun b hb => cool b (by simp [hb])) _ (stepValid hp _ _),
        next, List.length_cons]
    split
    · rename_i reset
      have h : s.mode = .normal ∨ s.streak + (xs.length + 1) ≥ p.required :=
        reset.imp_right (by omega)
      simp [initial, h]
    · dsimp only
      rw [show s.streak + 1 + xs.length = s.streak + (xs.length + 1) by omega]

-- #440. Blood publishes one atomic u64. Millisecond ticks come from an
-- unsigned nanosecond clock. The mode uses 0, 1 or 2, the next 16 bits
-- hold a valid streak. All other bits hold the monotonic millisecond tick.
theorem readingFits {p : Policy} {s : State} (hp : p.valid) (hs : s.valid p)
    {ns : Nat} (clock : ns < 2^64) :
    ns / 1000000 < 2^46 ∧ s.streak < 2^16 := by
  unfold Policy.valid at hp
  unfold State.valid at hs
  omega

def packReading (ms streak mode : BitVec 64) : BitVec 64 :=
  (ms <<< 18) ||| (streak <<< 2) ||| mode

theorem readingRoundTrip (ms streak mode : BitVec 64)
    (time : ms < BitVec.ofNat 64 (2^46)) (count : streak < 65536) (decision : mode ≤ 2) :
    let word := packReading ms streak mode
    word >>> 18 = ms ∧ (word >>> 2) &&& 65535 = streak ∧ word &&& 3 = mode := by
  unfold packReading
  bv_decide

-- Only a new exchange is considered here. The caller owns the permit
-- through response completion and must serialize the check and increment.
inductive Action where
  | keep | finishAndClose | reject
  deriving DecidableEq

def admit (s : State) (used limit : Nat) : Action :=
  if used ≥ limit then .reject
  else match s.mode with
    | .normal => .keep
    | .drain => .finishAndClose
    | .refuse => .reject

theorem accepted (s : State) (used limit : Nat) :
    admit s used limit ≠ .reject ↔ used < limit ∧ s.mode ≠ .refuse := by
  cases h : s.mode <;> simp [admit, h] <;> split <;> simp <;> omega

theorem retiring (s : State) (used limit : Nat) :
    admit s used limit = .finishAndClose ↔ used < limit ∧ s.mode = .drain := by
  cases h : s.mode <;> simp [admit, h] <;> split <;> simp <;> omega

theorem bounded (s : State) {used limit : Nat} (cap : used ≤ limit) :
    let after := if admit s used limit = .reject then used else used + 1
    used ≤ after ∧ after ≤ limit := by
  dsimp
  split
  · exact ⟨Nat.le_refl _, cap⟩
  · rename_i h
    exact ⟨Nat.le_succ _, Nat.succ_le_of_lt ((accepted s used limit).mp h).1⟩

-- One policy, prior state and observation per line. Values outside
-- the sample range exercise fallback. Invalid policies and states fail.
def runLine (line : String) : String := Id.run do
  let some [low, drain, refuse, required, mode, streak, cpu, memory] :=
    (line.trim.splitOn " ").mapM String.toNat? | return "invalid"
  let p : Policy := ⟨low, drain, refuse, required⟩
  let m : Mode ← match mode with
    | 0 => pure .normal
    | 1 => pure .drain
    | 2 => pure .refuse
    | _ => return "invalid"
  let s : State := ⟨m, streak⟩
  if ¬ p.valid ∨ ¬ s.valid p then return "invalid"
  let next := step p s ⟨cpu, memory⟩
  let code := match next.mode with
    | .normal => 0
    | .drain => 1
    | .refuse => 2
  return s!"{code} {next.streak}"

end Overload

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    IO.println (Overload.runLine line)
