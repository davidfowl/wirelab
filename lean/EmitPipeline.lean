import PipelineEffects
import Lean.Data.Json

open PipelineEffects

-- Each application gets fresh targets for each history. The runner maps
-- these symbolic one-byte keys to distinct request targets.
def history (i : Nat) : List Request :=
  let a : Key := [0]
  let b : Key := [1]
  let key := fun bit => if i.testBit bit then b else a
  [.put a [0,13,10], .put b [1,13,10],
   .put (key 0) [2,13,10], .get (key 1),
   .put (key 2) [3,13,10], .get (key 3),
   .get a, .get b]

def encode : Request → String × List Nat × List Nat
  | .put k v => ("PUT", k.map UInt8.toNat, v.map UInt8.toNat)
  | .get k => ("GET", k.map UInt8.toNat, [])

def main : IO Unit := do
  for i in [:16] do
    let requests := history i
    let replies := (execute (fun _ => none) requests).2
    let rows := requests.zipWith (fun req rep =>
      (encode req, rep.1, rep.2.map UInt8.toNat)) replies
    IO.println (Lean.toJson rows).compress
