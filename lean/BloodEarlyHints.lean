import EarlyHints

namespace BloodEarlyHints
open EarlyHints

-- The extractor recognizes the guard of send_hints. The two naturals
-- model unsigned 64-bit slots. The encoder result is a separate input.
structure Guard where
  equal : Bool     -- icmp eq vs ne
  invert : Bool    -- xor the encoder result with this bit

inductive Action where
  | refuse
  | skip    -- continue without encoding, writing or flushing
  | write   -- continue only after a successful write and flush
  deriving DecidableEq

-- skipOn is the value of the legacy flag that bypasses the encoder.
def choose (code : Guard) (skipOn legacy : Bool) (count allowed : Nat) (valid : Bool) : Action :=
  if (count == allowed) == code.equal then .refuse
  else if legacy == skipOn then .skip
  else if valid ^^ code.invert then .refuse else .write

-- HTTP/1.1 must honor an admitted hint. Compare the next decision to
-- the whole exchange, including any 100 that used one slot.
def ModernExact (code : Guard) (skipOn : Bool) : Prop :=
  ∀ (cap : Nat) (continued : Bool) (prior : List (List String))
    (next : List String) (q : Request) (qs : List Request) (valid : Bool),
    prior.length + continued.toNat ≤ cap →
    let action := choose code skipOn false prior.length (cap - continued.toNat) valid
    (action = .write ↔ valid = true ∧ (run cap cap (q :: qs)
      (writes (plan continued (prior ++ [next])))).stop = .ready) ∧ action ≠ .skip

-- RFC 9110 §15.2 forbids 1xx for HTTP/1.0. The local callback allowance
-- still applies, even if no hint is sent. A legacy request has no 100.
def VersionExact (code : Guard) (skipOn : Bool) : Prop :=
  ModernExact code skipOn ∧
  ∀ (count cap : Nat) (valid : Bool), count ≤ cap →
    choose code skipOn true count cap valid = if count < cap then .skip else .refuse

theorem versionCharacterize (code : Guard) (skipOn : Bool) :
    VersionExact code skipOn ↔ code.equal = true ∧ code.invert = true ∧ skipOn = true := by
  constructor
  · intro spec
    have test := spec.1 1 false [] [] ⟨0, "GET"⟩ [] true (by decide)
    simp only [allowance] at test
    cases code with
    | mk a b => cases a <;> cases b <;> cases skipOn <;> simp [choose] at test ⊢
  · rintro ⟨eq, inv, rfl⟩
    constructor
    · intro cap continued prior next q qs valid fits
      simp only [allowance]
      by_cases h : prior.length = cap - continued.toNat <;>
        cases valid <;> simp [choose, eq, inv, h] <;> omega
    · intro count cap valid fits
      by_cases h : count = cap
      · simp [choose, eq, h]
      · simp [choose, eq, h, Nat.lt_of_le_of_ne fits h]

-- Model an application offering a finite sequence of hints. Each bit
-- says whether that hint would encode. Assume successful callbacks,
-- deadlines and transport. Count callbacks and emitted 103s separately.
def counts (code : Guard) (skipOn legacy : Bool) (count cap : Nat) : List Bool → Nat × Nat
  | [] => (0, 0)
  | valid :: rest =>
    match choose code skipOn legacy count cap valid with
    | .refuse => (0, 0)
    | .skip =>
      let (calls, sent) := counts code skipOn legacy (count + 1) cap rest
      (calls + 1, sent)
    | .write =>
      let (calls, sent) := counts code skipOn legacy (count + 1) cap rest
      (calls + 1, sent + 1)

theorem legacyCounts {code : Guard} {skipOn : Bool} (spec : VersionExact code skipOn)
    (count cap : Nat) (hints : List Bool) (fits : count ≤ cap) :
    counts code skipOn true count cap hints = (min (cap - count) hints.length, 0) := by
  induction hints generalizing count with
  | nil => simp [counts]
  | cons valid rest ih =>
    rw [counts, spec.2 count cap valid fits]
    by_cases room : count < cap
    · rw [if_pos room]
      simp [ih (count + 1) room]
      omega
    · rw [if_neg room]
      simp [Nat.sub_eq_zero_of_le (Nat.le_of_not_lt room)]

#print axioms versionCharacterize
#print axioms legacyCounts
end BloodEarlyHints
