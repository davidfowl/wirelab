import Std

namespace Remember

def save (parked : Bool) (bytes : Nat) (upload : Bool) :=
  parked && bytes != 0 && !upload

def restore (seen field : Nat) := if seen = 0 then 0 else field

theorem onlyHead (parked : Bool) (bytes : Nat) (upload : Bool) :
    save parked bytes upload ↔ parked ∧ bytes ≠ 0 ∧ !upload := by
  simp [save, and_assoc]

-- The offset after the last LF is bounded by the bytes of the complete
-- lines already accepted. These are explicit assumptions on the parser.
theorem fits (requestLine fields start used : Nat)
    (line : requestLine ≤ 8192 + 2) (budget : fields ≤ 65536)
    (offset : start ≤ requestLine + fields) (count : used ≤ 100) :
    start % 2^32 = start ∧ used % 2^32 = used := by
  constructor <;> apply Nat.mod_eq_of_lt <;> omega

-- On the next await_head call, only an actual resumed head has
-- a nonzero judged prefix. Other phases must skip the call or reset.
theorem handoff (parked upload : Bool) (bytes old start : Nat)
    (bounded : start < 2^32) :
    let active := save parked bytes upload
    let field := if active then start % 2^32 else old
    let seen := if active then bytes else 0
    restore seen field = if active then start else 0 := by
  by_cases h : save parked bytes upload
  · have pos := ((onlyHead parked bytes upload).mp h).2.1
    simp [h, restore, pos, Nat.mod_eq_of_lt bounded]
  · simp [h, restore]

-- Four persistent connections may carry at most 99 requests each
-- across either end of the measured interval. Assume exactly one
-- redial for every group of 100 and no other replacements.
theorem replacementBound (initial final dials : Nat)
    (hi : initial ≤ 4 * 99) (hf : final ≤ 4 * 99)
    (accounted : initial + 40000 = dials * 100 + final) :
    397 ≤ dials ∧ dials ≤ 403 := by
  omega

end Remember

def main : IO Unit := do
  for p in [false, true] do
    for n in [0, 1, 8192, 65536, 73730] do
      for u in [false, true] do
        IO.println s!"{p} {n} {u} {Remember.save p n u}"
