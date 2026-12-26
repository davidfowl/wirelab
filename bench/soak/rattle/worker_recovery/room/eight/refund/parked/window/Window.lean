-- request_body.rs Cursor::step_direct. In room.rs Intake::input, part()
-- can precede the first read, or follow an attempted read. Only the former
-- skips resizing in the candidate. Retries use the same absolute end.
def request (late called : Bool) (start window left : Nat) : Option Nat :=
  if late && !called then none else some (start + min window left)

-- none = no callback. some bytes = callback ran, with the bytes reported
-- by the final result ([] for error or EOF). Assume the same read outcome,
-- no overflow, successful allocation and writes confined to the suffix.
-- Bytes after the reported count are immaterial, represented here by zeros.
def step (late : Bool) (body : List UInt8) (window left : Nat)
    (input : Option (List UInt8)) : List UInt8 :=
  let n := body.length
  let target := (request late input.isSome n window left).getD n
  let bytes := input.getD []
  let dst := List.replicate (target - n) (0 : UInt8)
  let written := bytes.take dst.length ++ dst.drop bytes.length
  (body ++ written).take (n + bytes.length)

theorem parked (body : List UInt8) (window left : Nat) :
    step false body window left none = body ∧
    step true body window left none = body ∧
    request true false body.length window left = none := by
  simp [step, request]

theorem readResult (body bytes : List UInt8) (window left : Nat)
    (fits : bytes.length ≤ min window left) (late : Bool) :
    step late body window left (some bytes) = body ++ bytes ∧
    (step late body window left (some bytes)).length = body.length + bytes.length := by
  have result : step late body window left (some bytes) = body ++ bytes := by
    simp [step, request, Nat.add_sub_cancel_left, List.take_append,
      List.take_of_length_le fits]
  simp [result]

-- Lower bound only, assuming Vec never shrinks on truncate and capacity
-- covers every successful resize. No exact allocator growth or RSS claim.
def required (capacity : Nat) (target : Option Nat) : Nat :=
  max capacity (target.getD 0)

theorem skipped (capacity start window left : Nat) :
    required capacity (request true false start window left) = capacity := by
  simp [request, required]

theorem attempted (start window left : Nat) :
    request true true start window left = request false true start window left := by
  rfl

example (left : Nat) (h : 16384 ≤ left) :
    request false false 8192 16384 left = some 24576 ∧
    required 8192 (request false false 8192 16384 left) = 24576 ∧
    required 8192 (request true false 8192 16384 left) = 8192 := by
  simp [request, required, Nat.min_eq_left h]
  decide
