import Expect
open Expect
def main : IO Unit := do
  IO.println limit
  for sent in [false,true] do
    for ev in [Event.grant, Event.hint, Event.terminal] do
      IO.println (code (decideStep sent ev))
