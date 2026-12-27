-- SocketWatch.Watch on a Linux nanosecond clock. Assume positive served,
-- monotone elapsed readings, no overflow and the same incoming cost.
-- C# division of a negative difference rounds toward zero.
def update (cost average : Nat) : Nat :=
  if cost ≤ average then cost + (average - cost) / 16
  else cost - (cost - average) / 16

theorem ordered (cost prefixTime total served : Nat) (pos : 0 < served) (h : prefixTime ≤ total) :
    update cost (prefixTime / served) ≤ update cost (total / served) := by
  have : prefixTime / served ≤ total / served :=
    (Nat.le_div_iff_mul_le pos).mpr (Nat.le_trans (Nat.div_mul_le_self _ _) h)
  unfold update
  split <;> split <;> omega

-- One update only. Sharing changes subsequent batch composition.
theorem share (cost prefixTime total served : Nat) (pos : 0 < served) (h : prefixTime ≤ total)
    (starts : 50000 < update cost (prefixTime / served)) :
    50000 < update cost (total / served) :=
  Nat.lt_of_lt_of_le starts (ordered cost prefixTime total served pos h)

example : update 51000 20000 = 49063 ∧ update 51000 70000 = 52187 := by decide
example : update 50000 49985 = 50000 ∧ update 50000 50015 = 50000 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let [some cost, some n, some a, some b] := (arg.splitOn ",").map String.toNat?
      | throw (IO.userError "expected cost,served,prefix,total")
    if n == 0 || b < a then throw (IO.userError "invalid sample")
    IO.println s!"{update cost (a / n)} {update cost (b / n)}"
