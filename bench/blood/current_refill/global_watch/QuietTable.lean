import Std

-- One local table. None covers vacancies and guests currently owned by
-- workers. A parked guest has the stamp published by sit, including NEVER
-- for a partial head, upload or closing guest. No age test is needed here.
def never : Nat := 2^64 - 1
abbrev Seat := Option Nat

def bit : Seat → Nat
  | none => 0
  | some stamp => if stamp = never then 0 else 1

def idle : List Seat → Nat
  | [] => 0
  | s :: rest => bit s + idle rest

def probeTable (grouped : Bool) (before : Nat) : Bool :=
  !grouped || decide (before ≠ 0)

def wakeTable (grouped full : Bool) (before after : Nat) : Bool :=
  grouped && full && decide (before = 0 ∧ after ≠ 0)

theorem bounded (xs : List Seat) : idle xs ≤ xs.length := by
  induction xs with
  | nil => simp [idle]
  | cons s xs ih =>
    have h : bit s ≤ 1 := by
      cases s with
      | none => simp [bit]
      | some stamp => simp [bit]; split <;> omega
    simp only [idle, List.length_cons]
    omega

-- Replacing one seat under the table lock removes exactly its contribution.
-- With old = none this covers sit, with fresh = none it covers stand.
theorem replaceSeat (left right : List Seat) (old fresh : Seat) :
    bit old ≤ idle (left ++ old :: right) ∧
    idle (left ++ fresh :: right) =
      idle (left ++ old :: right) - bit old + bit fresh := by
  induction left with
  | nil => simp only [List.nil_append, idle]; omega
  | cons x xs ih => simp only [List.cons_append, idle]; omega

theorem wordBound (xs : List Seat) (width : xs.length < 2^64) :
    idle xs < 2^64 := Nat.lt_of_le_of_lt (bounded xs) width

theorem skipExcludes (grouped : Bool) (xs : List Seat)
    (skip : probeTable grouped (idle xs) = false)
    (stamp : Nat) (member : some stamp ∈ xs) : stamp = never := by
  have zero : idle xs = 0 := by
    cases grouped <;> simp_all [probeTable]
  clear skip
  induction xs with
  | nil => simp at member
  | cons x xs ih =>
    simp [idle] at zero
    rcases List.mem_cons.mp member with h | h
    · subst x
      by_cases same : stamp = never
      · exact same
      · simp [bit, same] at zero
    · exact ih h zero.2

-- First idle publication makes the next scan eligible and requests a
-- notification. TLC checks the independent watch and waker interleaving.
theorem firstReturn (left right : List Seat) (stamp : Nat) (finite : stamp ≠ never)
    (zero : idle (left ++ none :: right) = 0) :
    let after := idle (left ++ some stamp :: right)
    wakeTable true true 0 after = true ∧ probeTable true after = true := by
  have step := (replaceSeat left right none (some stamp)).2
  simp [zero, bit, finite] at step
  simp [step, wakeTable, probeTable]

def main : IO Unit := do
  for grouped in [false, true] do
    for full in [false, true] do
      for before in [0, 1, 2] do
        for after in [0, 1, 2] do
          IO.println s!"{grouped} {full} {before} {after} {probeTable grouped before} {wakeTable grouped full before after}"
