import TrailerNames
import DeclarationBytes

namespace DeclarationAppend
open Trailers TrailerEnvelope

-- Model successful appends of ASCII names. The two helper shapes are
-- recognized in Release CIL and pre-optimization Blood IR respectively.
def append (old name : Bytes) : Bytes :=
  if old.isEmpty then name else old ++ [44, 32] ++ name

def cil (old name : Bytes) : Bytes :=
  (if old.length ≤ 0 then old else old ++ DeclarationBytes.cil) ++ name

def blood (old name : Bytes) : Bytes :=
  (if old.length != 0 then old ++ DeclarationBytes.blood else old) ++ name

theorem unique (old name result : Bytes) :
    DeclarationBytes.spec old name result ↔ result = append old name := by
  cases old <;> simp [DeclarationBytes.spec, append]

theorem cilAgreement : cil = append := by
  funext old name
  cases old <;> simp [cil, append, DeclarationBytes.cil]

-- The C# writer starts after the header prefix in a shared byte buffer.
-- Given that offset, its Count comparison tests exactly slice emptiness.
theorem cilAtOffset (start : Nat) (old name : Bytes) :
    (if start + old.length ≤ start then old else old ++ DeclarationBytes.cil) ++ name =
      append old name := by
  rw [← cilAgreement]
  have empty : start + old.length ≤ start ↔ old.length ≤ 0 := by omega
  simp only [cil, empty]

theorem bloodAgreement : blood = append := by
  funext old name
  cases old <;> simp [blood, append, DeclarationBytes.blood]

theorem fold (fs : List Field) (acc : Bytes) :
    (fs.map TrailerPairs.Field.name).foldl append acc =
      acc ++ (if acc.isEmpty || fs.isEmpty then [] else [44, 32]) ++ join fs := by
  induction fs generalizing acc with
  | nil => simp [join]
  | cons f fs ih =>
    rw [List.map_cons, List.foldl_cons, ih, join]
    have h : (append acc f.name).isEmpty = false := by
      cases acc <;> simp [append, f.nonempty]
    rw [h, Bool.false_or]
    cases acc <;> simp [append, List.append_assoc]

theorem readback (step : Bytes → Bytes → Bytes) (correct : step = append)
    (fs : List Field) (ok : TrailerNames.valid fs) (present : fs ≠ []) :
    TrailerNames.members [] (32 :: (fs.map TrailerPairs.Field.name).foldl step []) =
      fs.map TrailerPairs.Field.name := by
  rw [correct, fold]
  simpa using TrailerNames.recover fs ok present

#print axioms unique
#print axioms cilAgreement
#print axioms cilAtOffset
#print axioms bloodAgreement
#print axioms fold
#print axioms readback
end DeclarationAppend
