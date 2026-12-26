import Std

namespace Commit

-- Successful pipelined schedule. The observer must distinguish invocation
-- from completion and report every event. A flush completion is a host
-- observation, not proof of receipt by a client.
def ioSteps (n : Nat) : List String :=
  [s!"w{n}", s!"W{n}", s!"f{n}", s!"F{n}"]

def hints : Nat → List String
  | 0 => []
  | n + 1 => hints n ++ ioSteps (n + 1) ++ [s!"c{n + 1}"]

def expected (n : Nat) := hints n ++ ["end", "next", "done"]

def accepts (n : Nat) (events : List String) : Bool := events == expected n

theorem size (n : Nat) : (hints n).length = 5 * n := by
  induction n with
  | zero => rfl
  | succ n ih => simp [hints, ioSteps, ih]; omega

private theorem split (i n : Nat) (le : i ≤ n) :
    ∃ rest, hints n = hints i ++ rest := by
  induction n with
  | zero =>
    have : i = 0 := by omega
    subst i
    exact ⟨[], rfl⟩
  | succ n ih =>
    by_cases h : i = n + 1
    · subst i; exact ⟨[], by simp⟩
    obtain ⟨tail, eq⟩ := ih (by omega)
    exact ⟨tail ++ ioSteps (n + 1) ++ [s!"c{n + 1}"], by simp [hints, eq]⟩

-- For each callback, its exact prefix includes all earlier callbacks,
-- then both the start and completion of this write and this flush.
theorem callback (n i : Nat) (events : List String) (ok : accepts n events = true)
    (inside : i < n) :
    events.take (5 * i + 4) = hints i ++ ioSteps (i + 1) ∧
    events[5 * i + 4]? = some s!"c{i + 1}" := by
  obtain ⟨tail, eq⟩ := split (i + 1) n inside
  have bound : (hints i ++ ioSteps (i + 1)).length = 5 * i + 4 := by
    simp [size, ioSteps]
  have shape : events = (hints i ++ ioSteps (i + 1)) ++
      (s!"c{i + 1}" :: (tail ++ ["end", "next", "done"])) := by
    simp only [accepts, beq_iff_eq, expected] at ok
    simp [ok, eq, hints, List.append_assoc]
  rw [shape, ← bound]
  generalize hints i ++ ioSteps (i + 1) = prior
  simp

end Commit

-- The runner checks the mask and coverage separately. Preserve its spelling
-- for diagnostics and compare every remaining token, including the suffix.
def main : IO UInt32 := do
  let input ← IO.getStdin
  let mut seen := false
  let mut failed := false
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    seen := true
    let row := if line.endsWith "\r\n" then line.dropRight 2 else if line.endsWith "\n" then line.dropRight 1 else line
    match row.splitOn " " with
    | mask :: events =>
      if mask.isEmpty || !Commit.accepts 2 events then
        IO.println ("reject " ++ if mask.isEmpty then "?" else mask)
        failed := true
    | [] =>
      IO.println "reject ?"
      failed := true
  if !seen then IO.println "reject ?"
  return if failed || !seen then 1 else 0
