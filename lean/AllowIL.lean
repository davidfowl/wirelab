import MethodsIL
import AllowBytes

namespace AllowIL
open Methods MethodsIL

def spelling : Verb → String
  | .retrieve => "GET" | .head => "HEAD" | .post => "POST" | .options => "OPTIONS"
  | .unsupported => ""

-- The only permitted method body loads the array, indexes by its argument,
-- loads a string reference and returns it without any other instructions.
def read (code token : List Nat) (values : List String) (i : Nat) : Option String :=
  match code with
  | [0x7e,a,b,c,d,0x02,0x9a,0x2a] =>
      if [a,b,c,d] == token then values[i]? else none
  | _ => none

def allow (r : Resource) :=
  read AllowBytes.code AllowBytes.token AllowBytes.values (row r)

theorem rendered (r : Resource) :
    allow r = some (String.intercalate ", " ((advertised r).map spelling)) := by
  cases r <;> decide

theorem refused (r : Resource) (v : Verb) (h : run r v = some 405) :
    ∃ methods : List Verb, allow r = some (String.intercalate ", " (methods.map spelling)) ∧
      methods.Nodup ∧ v ∉ methods ∧
      ∀ w, w ∈ methods ↔ (run r w).getD 501 < 400 := by
  rw [lookup] at h
  have code := Option.some.inj h
  refine ⟨advertised r, rendered r, (allowComplete r v).1, ?_, ?_⟩
  · rw [(allowComplete r v).2, code]; decide
  · intro w
    rw [lookup]
    exact (allowComplete r w).2

-- Every 405 has a matching successful resource OPTIONS. Both receive
-- exactly the same serialized capability list, with OPTIONS included.
theorem discoverable (r : Resource) (v : Verb) (h : run r v = some 405) :
    run r .options = some 204 ∧ Verb.options ∈ advertised r ∧
    allow r = some (String.intercalate ", " ((advertised r).map spelling)) := by
  rw [lookup] at h
  have known := ((Methods.exact r v).2.2.2.2.mp (Option.some.inj h)).1
  refine ⟨?_,?_,rendered r⟩
  · rw [lookup, (Methods.exact r .options).2.1.mpr ⟨rfl,known⟩]
  · exact (Methods.exact r .options).1.mp
      (Or.inr ((Methods.exact r .options).2.1.mpr ⟨rfl,known⟩))

#print axioms discoverable
#print axioms refused
end AllowIL
