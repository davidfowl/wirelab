import BodyWrite
import Capacity

namespace Caller

-- The inspector resolves the tokens against each measured DLL. The slice
-- begins with plan, chunked and size already on the evaluation stack.
structure Site where
  code : List Nat
  output : List Nat
  free : List Nat
  count : List Nat
  maximum : List Nat
  select : List Nat

-- ldarg.0, ldflda output, call get_Free. A small writer follows with
-- ldc.i4 8192, ldarg.0, ldflda output, call get_Count, sub, call Max.
-- Both end by calling SelectWrite. Match the entire slice, including the
-- field token on both loads and the signed subtraction in operand order.
def decode (s : Site) : Option Bool :=
  let receiver := [0x02, 0x7c] ++ s.output
  let free := receiver ++ [0x28] ++ s.free
  let room := [0x20, 0, 32, 0, 0] ++ receiver ++ [0x28] ++ s.count ++
    [0x59, 0x28] ++ s.maximum
  let select := [0x28] ++ s.select
  if s.code == free ++ select then some false
  else if s.code == free ++ room ++ select then some true
  else none

def dispatch (s : Site) (capacity count plan size : Nat) (chunks : Bool) :=
  (decode s).bind fun small =>
    BodyWrite.compiled plan size
      (if small then Capacity.room capacity count else capacity - count) chunks

-- For count ≤ capacity ≤ 8192 the signed subtraction is in range.
-- The two calls may have different physical arrays, but must agree on
-- placement for every plan, including suppression and chunked content.
theorem same (stock candidate : Site)
    (original : decode stock = some false) (changed : decode candidate = some true)
    (capacity count plan size : Nat) (chunks : Bool)
    (small : capacity ≤ 8192) :
    dispatch candidate capacity count plan size chunks =
      dispatch stock 8192 count plan size chunks := by
  have eq := Capacity.sameFree capacity count small
  simp [dispatch, original, changed, eq, Capacity.stock]

theorem fixed (candidate : Site) (changed : decode candidate = some true)
    (capacity count size : Nat) (valid : count ≤ capacity) (small : capacity ≤ 8192)
    (positive : 0 < size) :
    dispatch candidate capacity count 3 size false =
      some (if count + size ≤ 8192 then BodyWrite.Placement.combined
            else BodyWrite.Placement.separate) := by
  have fits := Capacity.boundary capacity count size valid small
  simp [dispatch, changed, BodyWrite.selection, positive, fits, Capacity.stock]

-- A 4-digit body length and a 78-byte head just fit. Changing the budget
-- by one byte leaves the compiled selector correct for its supplied input.
theorem lostFit :
    BodyWrite.compiled 3 8114 (8191 - 78) false = some BodyWrite.Placement.separate ∧
    BodyWrite.compiled 3 8114 (8192 - 78) false = some BodyWrite.Placement.combined := by
  rw [BodyWrite.selection, BodyWrite.selection]
  decide

#print axioms same
#print axioms fixed
#print axioms lostFit
end Caller
