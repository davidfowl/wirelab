import Std

namespace Ledger

-- A and B are listeners. The two serial hosts can replace their incumbent
-- with a new owner, but a queued connection holds no credit.
inductive Owner where
  | a | b | c | d | cq | dq
  deriving DecidableEq
open Owner

def cost : Owner → Nat
  | cq | dq => 3
  | _ => 2

def host : Owner → Owner
  | cq => c
  | dq => d
  | x => x

inductive Event where
  | grant (owner : Owner)
  | release (owner : Owner)
open Event

structure State where
  free : Nat
  live : List Owner

def held (xs : List Owner) := (xs.map cost).sum

def step (s : State) : Event → Option State
  | grant x =>
    if cost x ≤ s.free ∧ host x ∉ s.live.map host then
      some ⟨s.free - cost x, x :: s.live⟩
    else none
  | release x =>
    if x ∈ s.live then some ⟨s.free + cost x, s.live.erase x⟩ else none

private theorem refund {xs : List Owner} {x : Owner} (h : x ∈ xs) :
    held xs = cost x + held (xs.erase x) := by
  suffices ∀ {ys zs : List Owner}, ys.Perm zs → held ys = held zs by
    simpa [held] using this (List.perm_cons_erase h)
  intro ys zs p
  induction p with
  | nil => rfl
  | cons _ _ ih => simp [held] at *; exact ih
  | swap => simp [held, Nat.add_left_comm]
  | trans _ _ ih₁ ih₂ => exact ih₁.trans ih₂

inductive Reachable (capacity : Nat) : State → Prop where
  | start : Reachable capacity ⟨capacity, []⟩
  | advance {s t e} : Reachable capacity s → step s e = some t → Reachable capacity t

theorem accounting {capacity s} (r : Reachable capacity s) :
    s.free + held s.live = capacity := by
  induction r with
  | start => rfl
  | @advance s t e _ move ih =>
    cases e with
    | grant x =>
      simp only [step] at move
      split at move
      · rename_i ok
        cases move
        simp [held] at ih ⊢
        omega
      · contradiction
    | release x =>
      simp only [step] at move
      split at move
      · rename_i member
        cases move
        rw [refund member] at ih
        exact (Nat.add_assoc _ _ _).trans ih
      · contradiction

theorem bound {capacity s} (r : Reachable capacity s) : held s.live ≤ capacity := by
  have := accounting r
  omega

-- Record every balance, including the state before the first event.
def snapshot (s : State) := (s.free, s.live.length)

def trace (s : State) : List Event → Option (List (Nat × Nat))
  | [] => some [snapshot s]
  | e :: es => do
    let t ← step s e
    return snapshot s :: (← trace t es)

def full : State := ⟨0, [d, c, b, a]⟩

theorem fullReachable : Reachable 8 full := by
  have a₁ : Reachable 8 ⟨6, [a]⟩ := .advance (e := grant a) .start rfl
  have b₁ : Reachable 8 ⟨4, [b, a]⟩ := .advance (e := grant b) a₁ rfl
  have c₁ : Reachable 8 ⟨2, [c, b, a]⟩ := .advance (e := grant c) b₁ rfl
  exact .advance (e := grant d) c₁ rfl

def schedule := [release a, release c, grant cq, release d, grant dq,
                 release cq, release dq, release b]

theorem witness : trace full schedule =
    some [(0,4), (2,3), (4,2), (1,3), (3,2), (0,3), (3,2), (6,1), (8,0)] := by decide

-- C and D can grant immediately after returning the old charge. The driver
-- samples only after each handoff, never requiring an intermediate balance.
def observed : List Nat := [0, 2, 1, 0, 3, 6, 8]
def stable := (trace full schedule).map
    (fun xs => xs.zipIdx.filterMap fun (n, i) => if i = 2 ∨ i = 4 then none else some n)

theorem barriers : stable.map (List.map Prod.fst) = some observed := by decide

#print axioms accounting
#print axioms bound
#print axioms witness
#print axioms barriers
end Ledger
