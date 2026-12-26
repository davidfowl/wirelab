import GrowBytes

namespace Grow

-- Tags 1 and 2 are count and pooled. Both short branches jump to offset 27
-- (8 + 19 and 16 + 11), skipping ldstr, newobj and throw (tags 3 and 4).
-- The only supported variation inserts ldc.i4.1; add after the second count
-- load. Its addition is safe even at the 16 MiB bound.
def decode (code : List Nat) : Option Nat := do
  let arg ← code[33]?
  let extra := if arg = 0x17 then [0x17, 0x58] else []
  guard (code == [2, 0x7b, 1, 0, 0, 0, 0x2c, 19, 2, 0x7b, 2, 0, 0, 0, 0x2d, 11,
                  0x72, 3, 0, 0, 0, 0x73, 4, 0, 0, 0, 0x7a, 2, 0x7b, 1, 0, 0, 0] ++
                 extra ++ [3, 0x28, 5, 0, 0, 0, 0x2c, 8, 2, 3, 0x28, 6, 0, 0, 0, 0x2a])
  return if extra.isEmpty then 0 else 1

-- Give private builds an explicit diagnostic. A tool failure or an
-- unrelated proof error is not a successful negative control.
#eval if decode GrowBytes.original == some 0 then "Grow accepted" else "Grow rejected"

end Grow
