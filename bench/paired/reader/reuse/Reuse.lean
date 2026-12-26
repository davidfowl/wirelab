import Std

namespace Reuse

-- One method, only calls with a backing object, in checkout order.
-- Assume stable object identities and managed thread IDs. An unseen ID is
-- new to this observation window, not necessarily a fresh allocation.
structure Call where
  box : Nat
  caller : Nat
  resumed : Nat

structure Counts where
  first : List Nat
  same : Nat
  other : Nat
  deriving DecidableEq

-- The history is newest first. Compare callers, never continuations.
def previous (id : Nat) : List Call → Option Nat
  | [] => none
  | c :: past => if c.box = id then some c.caller else previous id past

def count (past : List Call) : List Call → Counts
  | [] => ⟨[], 0, 0⟩
  | c :: rest =>
    let r := count (c :: past) rest
    match previous c.box past with
    | none => { r with first := c.box :: r.first }
    | some t => if t = c.caller then { r with same := r.same + 1 }
                else { r with other := r.other + 1 }

theorem partition (past calls : List Call) :
    (count past calls).first.length + (count past calls).same + (count past calls).other =
      calls.length := by
  induction calls generalizing past with
  | nil => rfl
  | cons c rest ih =>
    specialize ih (c :: past)
    simp only [count, List.length_cons]
    split <;> try split
    all_goals simp only [List.length_cons]; omega

-- The first observations cover precisely the IDs absent from the history.
theorem coverage (id : Nat) (past calls : List Call) :
    id ∈ (count past calls).first ↔ previous id past = none ∧ id ∈ calls.map Call.box := by
  induction calls generalizing past with
  | nil => simp [count]
  | cons c rest ih =>
    by_cases h : c.box = id
    · subst id
      cases hp : previous c.box past with
      | none => simp [count, hp]
      | some t => by_cases ht : t = c.caller <;> simp [count, hp, ht, ih, previous]
    · have ne := Ne.symm h
      cases hp : previous c.box past with
      | none => simp [count, hp, ne, ih, previous, h]
      | some t => by_cases ht : t = c.caller <;> simp [count, hp, ht, ne, ih, previous, h]

theorem distinct (past calls : List Call) : (count past calls).first.Nodup := by
  induction calls generalizing past with
  | nil => simp [count]
  | cons c rest ih =>
    cases hp : previous c.box past with
    | none => simp [count, hp, coverage, previous, ih]
    | some t => by_cases ht : t = c.caller <;> simp [count, hp, ht, ih]

-- From an empty history, any upper bound on the distinct observed IDs
-- gives a lower bound on repeat observations, regardless of thread changes.
theorem lower (calls : List Call) (limit : Nat) (bound : (count [] calls).first.length ≤ limit) :
    calls.length - limit ≤ (count [] calls).same + (count [] calls).other := by
  have := partition [] calls
  omega

def migrated (c : Call) : Bool := c.caller != c.resumed

-- A continuation moves, but both IDs are new. Conversely, neither
-- continuation moves when the same box is checked out on another thread.
theorem independent :
    let a : List Call := [⟨7, 1, 2⟩, ⟨8, 2, 2⟩]
    let b : List Call := [⟨7, 1, 1⟩, ⟨7, 2, 2⟩]
    a.any migrated = true ∧ count [] a = ⟨[7, 8], 0, 0⟩ ∧
    b.any migrated = false ∧ count [] b = ⟨[7], 0, 1⟩ := by decide

-- An intervening checkout of another ID does not change the previous
-- caller of box 7. Its last use here compares to thread 2, not thread 1.
example : count [] [⟨7, 1, 1⟩, ⟨7, 2, 2⟩, ⟨8, 1, 1⟩, ⟨7, 2, 1⟩] =
    ⟨[7, 8], 1, 1⟩ := by decide

-- With one outstanding GET per connection, each request starts with a
-- Fill. The other Fill calls are inside ReadLineBytes. A suspended head
-- awaits an initial Fill, a line or both. Aggregate counts cannot tell
-- which requests saw both. Check if *some* split explains these totals.
def feasible (requests nested regs lines waits heads : Nat) : Prop :=
  ∃ initial inner : Nat,
    initial + inner = regs ∧ initial ≤ requests ∧ inner ≤ nested ∧
    lines ≤ inner ∧ inner ≤ 15 * lines ∧ initial ≤ heads ∧ waits ≤ heads ∧ heads ≤ initial + waits

theorem interval (requests nested regs lines waits heads : Nat) :
    feasible requests nested regs lines waits heads ↔
      lines ≤ nested ∧ waits ≤ heads ∧
      max ((heads : Int) - waits) ((regs : Int) - min (nested : Int) (15 * lines)) ≤
        min (min (heads : Int) requests) ((regs : Int) - lines) := by
  constructor
  · rintro ⟨initial, inner, h⟩
    omega
  · intro h
    let initial := max (heads - waits) (regs - min nested (15 * lines))
    refine ⟨initial, regs - initial, ?_⟩
    unfold initial
    omega

#print axioms interval
#print axioms partition
#print axioms coverage
#print axioms distinct
#print axioms lower
#print axioms independent
end Reuse
