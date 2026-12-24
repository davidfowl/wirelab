import WriterBytes
namespace WriterPath
open WriterBytes

inductive Argument where
  | saved | absent
  deriving DecidableEq

-- Stack at entry contains the receiver for WhileSending plus the
-- receiver and arguments of Head or Pump. Check both calls and awaiter.
def decode (code readTask watch awaiter : List Nat) : Option Argument :=
  let ending := [40] ++ watch ++ [111] ++ awaiter
  if code == [40] ++ readTask ++ [2,123] ++ writer ++ ending then some .saved
  else if code == [40] ++ readTask ++ [20] ++ ending then some .absent
  else none

def head := decode headCode headRead headWrap headAwait
def body := decode bodyCode bodyRead bodyWrap bodyAwait

theorem both : head = some .saved ∧ body = some .saved := by decide
#print axioms both
end WriterPath
