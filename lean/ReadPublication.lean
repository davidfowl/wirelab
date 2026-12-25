import RequestEnd

namespace ReadPublication

-- The transport returned successfully. ReadCompletion.completion supplies
-- this law for the extracted C# guards. Other adapters can supply their own.
abbrev Guard := List Nat → Nat → Nat → Nat → Bool → Prop

def GuardSpec (guard : Guard) : Prop :=
  ∀ (prior : List Nat) (last body handler : Nat) (cancelled : Bool),
    guard prior last body handler cancelled ↔
      cancelled = false ∧ prior.sum + last < body ∧ prior.sum + last < handler

structure Sample where
  prior : List Nat
  last : Nat
  body : Nat
  handler : Nat
  cancelled : Bool

def timely (s : Sample) (extra : Nat) : Bool :=
  decide (s.prior.sum + s.last + extra < min s.body s.handler)

def authorized (s : Sample) := !s.cancelled && timely s 0

variable {guard : Guard}

theorem authorization (law : GuardSpec guard) (s : Sample) :
    authorized s = true ↔ guard s.prior s.last s.body s.handler s.cancelled := by
  rw [law]
  simp [authorized, timely, Nat.lt_min]

-- A positive payload slice selected by the decoder fits the destination.
-- Assume normal, non-overlapping memory access. Splits model any timing
-- during the copy. Cancellation on destination access precedes the first put.
inductive Event where
  | put (bytes : List UInt8)
  | cancel

structure Copy where
  bytes : List UInt8
  count : Nat
  cancelled : Bool

def step (c : Copy) : Event → Copy
  | .put bs => { c with bytes := c.bytes ++ bs, count := c.count + bs.length }
  | .cancel => { c with cancelled := true }

def payload : List Event → List UInt8
  | [] => []
  | .put bs :: rest => bs ++ payload rest
  | .cancel :: rest => payload rest

def signalled : List Event → Bool
  | [] => false
  | .put _ :: rest => signalled rest
  | .cancel :: _ => true

theorem copyExact (xs : List Event) (c : Copy) :
    xs.foldl step c = ⟨c.bytes ++ payload xs, c.count + (payload xs).length,
      c.cancelled || signalled xs⟩ := by
  induction xs generalizing c with
  | nil => simp [payload, signalled]
  | cons e xs ih =>
    rw [List.foldl_cons, ih]
    cases e <;> simp [step, payload, signalled, List.append_assoc, Nat.add_assoc]

-- A data read does not consume chunk delimiters, the zero chunk or trailers.
inductive Slice where
  | fixedFinal | fixedPartial | chunkData
  deriving DecidableEq

structure Result where
  published : List UInt8
  reported : Option Nat
  complete : Bool
  cancelled : Bool

def read (s : Sample) (prior : List UInt8) (part : Slice) (xs : List Event) : Result :=
  if authorized s then
    let c := xs.foldl step ⟨prior, 0, false⟩
    ⟨c.bytes, some c.count, part == .fixedFinal, c.cancelled⟩
  else ⟨prior, none, false, s.cancelled⟩

theorem published (law : GuardSpec guard) (s : Sample) (prior : List UInt8)
    (part : Slice) (xs : List Event)
    (yes : guard s.prior s.last s.body s.handler s.cancelled) :
    read s prior part xs =
      ⟨prior ++ payload xs, some (payload xs).length, part == .fixedFinal, signalled xs⟩ := by
  simp [read, (authorization law s).mpr yes, copyExact]

theorem rejected (law : GuardSpec guard) (s : Sample) (prior : List UInt8)
    (part : Slice) (xs : List Event)
    (no : ¬ guard s.prior s.last s.body s.handler s.cancelled) :
    read s prior part xs = ⟨prior, none, false, s.cancelled⟩ := by
  simp [read, authorization law s, no]

-- Normal handler return. These gates permit a response and, assuming a
-- successful write and otherwise persistent connection, a successor.
def respond (s : Sample) (r : Result) (later : Bool) (extra : Nat) : Bool :=
  r.reported.isSome && !(r.cancelled || later) && timely s extra

def reuse (s : Sample) (r : Result) (later : Bool) (extra : Nat) : Bool :=
  respond s r later extra && !RequestEnd.policy false r.complete

-- Rejecting every reply would satisfy the cancellation rule alone.
theorem responseIff (law : GuardSpec guard) (s : Sample) (prior : List UInt8)
    (part : Slice) (xs : List Event) (later : Bool) (extra : Nat) :
    respond s (read s prior part xs) later extra = true ↔
      guard s.prior s.last s.body s.handler s.cancelled ∧
      signalled xs = false ∧ later = false ∧
      s.prior.sum + s.last + extra < s.body ∧ s.prior.sum + s.last + extra < s.handler := by
  rw [← authorization law s]
  unfold read
  split <;> simp_all [respond, copyExact, timely, Nat.lt_min, and_assoc]

theorem stopped (s : Sample) (prior : List UInt8) (part : Slice) (xs : List Event)
    (later : Bool) (extra : Nat)
    (stop : signalled xs = true ∨ later = true ∨ timely s extra = false) :
    let r := read s prior part xs
    respond s r later extra = false ∧ reuse s r later extra = false := by
  simp only [reuse, respond, read]
  split
  · rcases stop with h | h | h <;> simp [copyExact, h]
  · simp

theorem framing (s : Sample) (prior : List UInt8) (part : Slice) (xs : List Event)
    (later : Bool) (extra : Nat) (ok : respond s (read s prior part xs) later extra = true) :
    reuse s (read s prior part xs) later extra = true ↔ part = .fixedFinal := by
  simp only [reuse, ok, Bool.true_and, Bool.not_eq_true']
  rw [RequestEnd.exact false _]
  unfold read at *
  split at * <;> simp_all [respond]

-- A second sample after the copy can report failure after exposing bytes.
def resample (r : Result) : Result :=
  if r.cancelled then { r with reported := none } else r

theorem resampleFails :
    let r := read ⟨[], 1, 10, 10, false⟩ [65] .fixedFinal [.cancel, .put [66]]
    r.reported = some 1 ∧ (resample r).reported = none ∧
    (resample r).published = [65, 66] ∧ (resample r).published ≠ [65] := by decide

#print axioms authorization
#print axioms copyExact
#print axioms published
#print axioms rejected
#print axioms responseIff
#print axioms stopped
#print axioms framing
#print axioms resampleFails
end ReadPublication
