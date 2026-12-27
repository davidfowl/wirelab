import Std

namespace Reader

-- Model the unread bytes in a reader returned by drive when a visit
-- parts. Bytes still in the socket are a separate, unchanged suffix.
inductive Link where
  | bare
  | buffered (bytes : List UInt8)

def park (bytes : List UInt8) : Link :=
  if bytes.isEmpty then .bare else .buffered bytes

def openReader : Link → List UInt8
  | .bare => []
  | .buffered bytes => bytes

theorem resume (bytes tail : List UInt8) :
    openReader (park bytes) ++ tail = bytes ++ tail := by
  cases bytes <;> rfl

-- A socket with unread bytes must not be collapsed to Bare.
example : openReader .bare ++ [69, 84] ≠ ([71] : List UInt8) ++ [69, 84] := by decide

-- Assume each admitted socket owns at most one live reader. Parked
-- sockets with unread bytes count, even when no worker serves them.
def requested (width active buffered : Nat) := width * (active + buffered)

theorem savings (active buffered : Nat) :
    requested 8192 active buffered = 2 * requested 4096 active buffered ∧
    requested 8192 active buffered - requested 4096 active buffered =
      4096 * (active + buffered) := by
  unfold requested
  omega

theorem limits (busy : active ≤ 64) (slots : active + buffered ≤ 512) :
    requested 4096 active 0 ≤ 262144 ∧ requested 4096 active buffered ≤ 2097152 := by
  unfold requested
  omega

-- Worker count alone is insufficient to bound all live buffers.
example : requested 4096 64 1 > 262144 := by decide

end Reader
