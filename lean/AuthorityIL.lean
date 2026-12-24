import Authority
import AuthorityBytes
namespace AuthorityIL

-- Restricted ECMA-335 semantics. A non-null reference is represented by
-- its string value. No instruction in this subset observes object identity.
def eval (target : Option String) (host : String) :
    Nat → List Nat → List (Option String) → Option String
  | n+1, 2::xs, s => eval target host n xs (target::s)
  | n+1, 3::xs, s => eval target host n xs (some host::s)
  | n+1, 0x25::xs, x::s => eval target host n xs (x::x::s)
  | n+1, 0x26::xs, _::s => eval target host n xs s
  | n+1, 0x2d::offset::xs, x::s =>
    if offset < 128 then eval target host n (if x.isSome then xs.drop offset else xs) s else none
  | _+1, [0x2a], [x] => x
  | _, _, _ => none

def run (target : Option String) (host : String) :=
  eval target host 8 AuthorityBytes.code []

theorem absolute (a h : String) : run (some a) h = some a := by rfl
theorem origin (h : String) : run none h = some h := by rfl

open Authority
-- The caller supplies the validated Host and parsed absolute authority.
theorem implementsAbsolute (a h : String) (fields : List Field)
    (valid : hosts fields = [some h]) :
    run (some a) h = select .other (.absolute a) fields := by
  rw [absolute,absoluteWins .other a h fields (by decide) valid]

theorem implementsOrigin (h : String) (fields : List Field)
    (valid : hosts fields = [some h]) :
    run none h = select .other .origin fields := by
  rw [origin]
  simp [select,(acceptsExactlyOne fields h).mpr valid]

#print axioms implementsAbsolute
#print axioms implementsOrigin
end AuthorityIL
