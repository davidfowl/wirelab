import Std

-- A client reaches its first possible handover after its final attempt.
-- Discounting earlier time saved cannot, on a fixed path, save more than
-- the duration of the chosen intervals. Allow the winning owner to change.
theorem tooLate {Owner : Type} (attempt budget saved : Owner → Int)
    (limit finish : Int) (bound : ∀ i, saved i ≤ budget i)
    (late : ∀ i, limit ≤ attempt i - budget i)
    (seat : ∃ i, attempt i - saved i ≤ finish) : limit ≤ finish := by
  obtain ⟨i, h⟩ := seat
  have := bound i
  have := late i
  omega

-- Conversion follows the arrival of the complete field section. The
-- remaining exchange includes the network, application and client work.
theorem otherBudget (exchange parse other : Int)
    (partition : parse + other ≤ exchange) : other ≤ exchange - parse := by
  omega

def main (args : List String) : IO Unit := do
  for launch in args do
    let rows := launch.splitOn "/"
    unless rows.length == 8 do throw (IO.userError "missing owner")
    let mut parseOnly := true
    let mut otherOnly := true
    for row in rows do
      let some [attempt, exchange, wall, cpu] := (row.splitOn ",").mapM String.toInt?
        | throw (IO.userError "expected attempt,exchange,wall,cpu")
      unless 0 ≤ cpu && cpu ≤ wall && wall ≤ exchange do throw (IO.userError "window")
      parseOnly := parseOnly && attempt - wall >= 1000000000
      otherOnly := otherOnly && attempt - (exchange - wall) >= 1000000000
    IO.println s!"{parseOnly} {otherOnly}"
