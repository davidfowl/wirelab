import Std

/- At most six consecutive 4 KiB pages intersect the table itself,
   even if its first byte is at the end of a page. This excludes heap
   metadata and all other objects on those pages. -/
theorem tablePages (offset : Nat) (inside : offset < 4096) :
    offset + 16634 ≤ 6 * 4096 := by omega

/- Subtracting the same amount at both cuts makes the original
   comparison harder by that amount, in scaled units. -/
theorem sameCredit (first later pages : Nat)
    (hf : pages ≤ first) (hl : pages ≤ later) :
    10 * (later - pages) > 11 * (first - pages) ↔
    10 * later + pages > 11 * first := by omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let [a, b] := arg.splitOn "," | throw (IO.userError "pair")
    let some first := a.toNat? | throw (IO.userError "first")
    let some later := b.toNat? | throw (IO.userError "later")
    unless min first later ≥ 24 do throw (IO.userError "missing resident pages")
    IO.println (decide (10 * (later - 24) > 11 * (first - 24)))
