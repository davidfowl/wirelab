import UpgradeFields
import UpgradeControl
import UpgradeClauses
import BloodUpgrade

namespace NativeUpgrade
open Upgrade UpgradeFields
open StrictLine (Bytes)

-- Both implementations count up. The portable contract counts down.
-- A failed update terminates the field. Keep zero separate from a
-- successful count, since no empty member has yet been seen at entry.
structure Machine where
  charge : Nat → Option Nat
  lookup : Nat → Bool → Option Nat

def encode (s : Cursor) := (index s.1, 16 - s.2)

def Refines (m : Machine) : Prop :=
  (∀ n, n ≤ 16 → m.charge n = if n < 16 then some (n + 1) else none) ∧
  (∀ s hit, m.lookup (index s) hit = some (index (step s hit)))

def update (m : Machine) (want : Protocol) (s : Nat × Nat) (raw : Bytes) :
    Option (Nat × Nat) := do
  match ← classify want raw with
  | none => return (s.1, ← m.charge s.2)
  | some b => return (← m.lookup s.1 b, s.2)

def line (m : Machine) (reset : Bool) (want : Protocol) (s : Nat × Nat) (raw : Bytes) :=
  (parts 44 raw).foldlM (update m want) (s.1, if reset then 0 else s.2)

def evaluate (m : Machine) (reset : Bool) (want : Protocol) (lines : List Bytes) :=
  lines.foldlM (line m reset want) (0, 0)

theorem items {m : Machine} (h : Refines m) (want : Protocol) (raw : List Bytes)
    (s : Cursor) (bound : s.2 ≤ 16) :
    raw.foldlM (update m want) (encode s) = (raw.foldlM (advance want) s).map encode := by
  induction raw generalizing s with
  | nil => rfl
  | cons x xs ih =>
    rcases s with ⟨q, n⟩
    change n ≤ 16 at bound
    cases item : classify want x with
    | none => simp [List.foldlM_cons, update, advance, item]
    | some value =>
      cases value with
      | some b =>
        simpa [List.foldlM_cons, update, advance, encode, item, h.2] using ih (step q b, n) bound
      | none =>
        have cost := h.1 (16 - n) (by omega)
        cases n with
        | zero => simp [List.foldlM_cons, update, advance, encode, item, cost]
        | succ k =>
          have inc : 16 - (k + 1) + 1 = 16 - k := by omega
          have room : 16 - (k + 1) < 16 := by omega
          have charged : m.charge (15 - k) = some (16 - k) := by
            rw [if_pos room, inc] at cost
            simpa using cost
          simpa [List.foldlM_cons, update, advance, encode, item, charged]
            using ih (q, k) (by simp; omega)

theorem compose {m : Machine} (h : Refines m) (want : Protocol) (lines : List Bytes) :
    evaluate m false want lines = (scan want 16 lines).map encode := by
  have flat : ∀ s, lines.foldlM (line m false want) s =
      (lines.flatMap (parts 44)).foldlM (update m want) s := by
    induction lines with
    | nil => intro; rfl
    | cons x xs ih =>
      intro s
      simp only [List.foldlM_cons, List.flatMap_cons, List.foldlM_append, line, Bool.false_eq_true,
        ↓reduceIte]
      rcases s with ⟨a, b⟩
      cases (parts 44 x).foldlM (update m want) (a, b) <;> simp [ih]
  unfold evaluate
  rw [flat]
  exact items h want _ (.noneYet, 16) (by decide)

-- The native theorem and typing runs check the functions against their
-- own clauses. Here we ask what ANY pair satisfying those clauses implies.
def rattle (charge : Nat → Nat) (lookup : Nat → Bool → Nat) : Machine where
  charge n := if charge n = 0 then none else some (charge n)
  lookup s hit := some (lookup s hit)

theorem rattleExact {cost : Nat → Nat} {lookup : Nat → Bool → Nat}
    (c : ∀ n, n ≤ 16 → chargeSpec n (cost n))
    (t : ∀ s b, s < 4 → stepSpec s b (lookup s b)) :
    Refines (rattle cost lookup) := by
  constructor
  · intro n hn
    obtain ⟨yes, no⟩ := c n hn
    by_cases room : n < 16
    · simp [rattle, room, yes room]
    · simp [rattle, room, no (by omega)]
  · intro s hit
    have spec := t (index s) hit (by cases s <;> decide)
    cases s <;> cases hit <;> simp_all [stepSpec, step, index, rattle]

theorem rattleAgreement {cost : Nat → Nat} {lookup : Nat → Bool → Nat}
    (c : ∀ n, n ≤ 16 → chargeSpec n (cost n))
    (t : ∀ s b, s < 4 → stepSpec s b (lookup s b))
    (want : Protocol) (lines : List Bytes) :
    evaluate (rattle cost lookup) false want lines = (scan want 16 lines).map encode :=
  compose (rattleExact c t) want lines

-- The exhausted case alone fails to say what a permitted charge must do.
theorem weakCharge :
    weakChargeSpec 1 1 ∧ weakChargeSpec 1 2 ∧ ¬ chargeSpec 1 1 ∧ chargeSpec 1 2 := by
  simp [weakChargeSpec, chargeSpec]

-- The checked Blood fragments increment before comparing. The interpreter
-- has no overflow or out-of-bounds path on a reachable state.
def blood (limit : Nat) (cells : List Nat) : Machine where
  charge used := if used + 1 ≤ limit then some (used + 1) else none
  lookup s b := cells[2 * s + b.toNat]?

theorem bounds (s : State) (b : Bool) (used : Nat) (h : used ≤ 16) :
    used + 1 < 2^64 ∧ 2 * index s + b.toNat < 8 := by
  constructor
  · omega
  · cases s <;> cases b <;> decide

theorem bloodExact : Refines (blood BloodReader.limit BloodReader.cells) := by
  constructor
  · intro n _
    simp [blood, BloodReader.limit]
    split <;> split <;> first | rfl | omega
  · intro s hit
    cases s <;> cases hit <;> decide

theorem bloodAgreement (want : Protocol) (lines : List Bytes) :
    evaluate (blood BloodReader.limit BloodReader.cells) BloodReader.reset want lines =
      (scan want 16 lines).map encode :=
  compose bloodExact want lines

open UpgradeControl in
theorem resetControl :
    evaluate (blood BloodReader.limit BloodReader.cells) BloodReader.reset chat [first, last] = none ∧
    evaluate (blood BloodReset.limit BloodReset.cells) BloodReset.reset chat [first, last] = some (1, 9) ∧
    evaluate (blood BloodReset.limit BloodReset.cells) BloodReset.reset chat [first ++ 44 :: last] = none := by
  decide

#print axioms weakCharge
#print axioms items
#print axioms compose
#print axioms rattleExact
#print axioms rattleAgreement
#print axioms bounds
#print axioms bloodExact
#print axioms bloodAgreement
#print axioms resetControl
end NativeUpgrade
