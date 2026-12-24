import Trailers
namespace TrailerPairs
open Trailers

-- Delimiter safety is weaker than full field validity. Name validation,
-- lowercase conversion, OWS removal and field policy happen upstream.
structure Field where
  name : Bytes
  value : Bytes
  nonempty : name ≠ []
  safeName : ∀ b ∈ name, b ≠ 58 ∧ b ≠ 13 ∧ b ≠ 10
  safeValue : ∀ b ∈ value, b ≠ 13 ∧ b ≠ 10

def render (f : Field) : Line where
  bytes := f.name ++ 58 :: f.value
  clean := by
    intro b hb
    rcases List.mem_append.mp hb with h | h
    · exact (f.safeName b h).2
    · rcases List.mem_cons.mp h with h | h
      · subst b; decide
      · exact f.safeValue b h
  nonempty := by simp

def separate (name : Bytes) : Bytes → Option (Bytes × Bytes)
  | [] => none
  | b :: bs =>
    if b = 58 then some (name,bs)
    else separate (name ++ [b]) bs

theorem firstColon (acc n v : Bytes) (h : ∀ b ∈ n, b ≠ 58) :
    separate acc (n ++ 58 :: v) = some (acc ++ n,v) := by
  induction n generalizing acc with
  | nil => simp [separate]
  | cons b bs ih =>
    simp only [List.forall_mem_cons] at h
    simp [separate,h.1,ih _ h.2]

theorem parseOne (f : Field) :
    separate [] (render f).bytes = some (f.name,f.value) := by
  simpa [render] using firstColon [] f.name f.value (fun b h => (f.safeName b h).1)

def write (fields : List Field) := encode (fields.map render) ++ [13,10]

def read (bytes : Bytes) : Option (List (Bytes × Bytes) × Bytes) := do
  let (ls,suffix) ← publish (feed (.scanning [] []) bytes)
  let pairs ← ls.mapM (separate [])
  return (pairs,suffix)

theorem parseMany (fs : List Field) :
    ((fs.map render).map Line.bytes).mapM (separate []) =
      some (fs.map fun f => (f.name,f.value)) := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    simp only [List.map_cons,List.mapM_cons,parseOne,ih]
    rfl

theorem pairsAndSuffix (fs : List Field) (suffix : Bytes) :
    read (write fs ++ suffix) = some (fs.map (fun f => (f.name,f.value)),suffix) := by
  unfold read write
  rw [roundTrip]
  simp only [Option.bind_some,Option.bind_eq_bind,Option.some_bind]
  rw [parseMany]
  rfl

end TrailerPairs
#print axioms TrailerPairs.pairsAndSuffix
