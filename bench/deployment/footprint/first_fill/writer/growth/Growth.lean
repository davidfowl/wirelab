import Std

namespace Growth

-- One buffered nonempty response, starting from an empty writer. The head
-- fits in the first 256 bytes. Assume these pool sizes on the measured runtime.
def bucket (minimum : Nat) : Nat :=
  if minimum ≤ 512 then 512
  else if minimum ≤ 1024 then 1024
  else if minimum ≤ 2048 then 2048
  else if minimum ≤ 4096 then 4096
  else 8192

-- A body beyond the original 8 KiB write budget stays in its own slice.
-- Count each rented capacity once, including the array returned during growth.
def rented (total : Nat) : Nat :=
  if total ≤ 256 ∨ 8192 < total then 256
  else 256 + bucket (max 512 total)

theorem extra (total : Nat) :
    8192 < rented total ↔ 4096 < total ∧ total ≤ 8192 := by
  unfold rented bucket
  (repeat' split) <;> omega

theorem overhead (total : Nat) : rented total ≤ 8192 + 256 := by
  unfold rented bucket
  (repeat' split) <;> omega

-- The simple keep-alive head has 74 constant octets and the decimal length.
def fixed (size : Nat) := rented (74 + (toString size).length + size)

theorem fourDigits (size : Nat) (digits : (toString size).length = 4) :
    8192 < fixed size ↔ 4019 ≤ size ∧ size ≤ 8114 := by
  unfold fixed
  rw [extra, digits]
  omega

#guard fixed 4018 == 4352 && fixed 4019 == 8448
#guard fixed 8114 == 8448 && fixed 8115 == 256

end Growth

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some size := line.trim.toNat? | throw (IO.userError "expected body length")
    if size == 0 || size > 9999 then throw (IO.userError "outside fixture range")
    IO.println (Growth.fixed size)
