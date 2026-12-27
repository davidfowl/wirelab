import Std

namespace Probe

def offersOne (spare used : Nat) := decide (spare = 0 ∧ used ≥ 4096)

-- A read of one byte appends at most one byte. Model an empty scratch
-- buffer on would-block and EOF. In either case leave the result tag
-- from the transport unchanged.
def appendStep (old : List UInt8) (first : Option UInt8) : List UInt8 :=
  match first with
  | none => old
  | some b => old ++ [b]

theorem empty (old) : appendStep old none = old := rfl

-- On progress, assume enough storage and the next receive gets the
-- remaining bytes unchanged. The two calls must not drop or repeat b.
theorem progress (old tail : List UInt8) (b : UInt8) :
    appendStep old (some b) ++ tail = old ++ (b :: tail) := by
  simp [appendStep]

-- At an exactly full power of two assume no reserve on a scratch miss
-- and one doubling on the first successful append. The tail can fill
-- that doubled block without another growth. This excludes any later
-- attempt to read past the doubled boundary.
theorem room (spare cap more : Nat) (eligible : offersOne spare cap = true)
    (bounded : 1 + more ≤ cap) :
    spare = 0 ∧ cap ≥ 4096 ∧ cap + 1 + more ≤ 2 * cap ∧ 2 * cap ≤ 2 * (cap + 1 + more) := by
  simp [offersOne] at eligible
  omega

end Probe

def main : IO Unit := do
  for used in [0, 2048, 4095, 4096, 4097, 8192] do
    for spare in [0, 1, 8192] do
      IO.println s!"{spare} {used} {Probe.offersOne spare used}"
