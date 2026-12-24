import Std
namespace Trailers

abbrev Bytes := List UInt8

-- Input to this layer consists of validated, normalized, nonempty field
-- lines. A name/value colon is part of the line, not a section delimiter.
structure Line where
  bytes : Bytes
  clean : ∀ b ∈ bytes, b ≠ 13 ∧ b ≠ 10
  nonempty : bytes ≠ []

inductive State where
  | scanning (rev : List Bytes) (line : Bytes)
  | afterCR (rev : List Bytes) (line : Bytes)
  | done (result : List Bytes) (suffix : Bytes)
  | failed
  deriving DecidableEq

def step : State → UInt8 → State
  | .scanning rev line, b =>
      if b = 13 then .afterCR rev line
      else if b = 10 then .failed
      else .scanning rev (line ++ [b])
  | .afterCR rev line, b =>
      if b ≠ 10 then .failed
      else if line = [] then .done rev.reverse []
      else .scanning (line :: rev) []
  | .done result suffix, b => .done result (suffix ++ [b])
  | .failed, _ => .failed

def feed (q : State) (xs : Bytes) := xs.foldl step q

def publish : State → Option (List Bytes × Bytes)
  | .done result suffix => some (result,suffix)
  | _ => none

def encode (ls : List Line) := ls.flatMap (fun l => l.bytes ++ [13,10])

theorem split (q : State) (a b : Bytes) :
    feed q (a ++ b) = feed (feed q a) b := List.foldl_append

theorem text (xs current : Bytes) (rev : List Bytes)
    (clean : ∀ b ∈ xs, b ≠ 13 ∧ b ≠ 10) :
    feed (.scanning rev current) xs = .scanning rev (current ++ xs) := by
  induction xs generalizing current with
  | nil => simp [feed]
  | cons b bs ih =>
    simp only [List.forall_mem_cons] at clean
    change feed (step (.scanning rev current) b) bs = _
    simp [step,clean.1.1,clean.1.2,ih _ clean.2]

theorem lineStep (l : Line) (rev : List Bytes) :
    feed (.scanning rev []) (l.bytes ++ [13,10]) = .scanning (l.bytes :: rev) [] := by
  rw [split,text _ _ _ l.clean]
  simp [feed,step,l.nonempty]

theorem pending (ls : List Line) (rev : List Bytes) :
    feed (.scanning rev []) (encode ls) = .scanning ((ls.map Line.bytes).reverse ++ rev) [] := by
  induction ls generalizing rev with
  | nil => simp [encode,feed]
  | cons l ls ih =>
    change feed _ ((l.bytes ++ [13,10]) ++ encode ls) = _
    rw [split,lineStep,ih]
    simp

theorem hidden (ls : List Line) :
    publish (feed (.scanning [] []) (encode ls ++ [13])) = none := by
  rw [split,pending]
  rfl

theorem preserve (result : List Bytes) (before tail : Bytes) :
    feed (.done result before) tail = .done result (before ++ tail) := by
  induction tail generalizing before with
  | nil => simp [feed]
  | cons b bs ih =>
    change feed (.done result (before ++ [b])) bs = _
    rw [ih]
    simp

theorem roundTrip (ls : List Line) (suffix : Bytes) :
    publish (feed (.scanning [] []) (encode ls ++ [13,10] ++ suffix)) =
      some (ls.map Line.bytes,suffix) := by
  rw [split,split,pending]
  have finish (rev : List Bytes) :
      feed (.scanning rev []) [13,10] = .done rev.reverse [] := by rfl
  rw [finish,preserve]
  simp [publish]

theorem badEnding (ls : List Line) (b : UInt8) (h : b ≠ 10) (suffix : Bytes) :
    publish (feed (.scanning [] []) (encode ls ++ [13,b] ++ suffix)) = none := by
  have fail : feed .failed suffix = .failed := by
    induction suffix with
    | nil => rfl
    | cons _ _ ih => exact ih
  rw [split,split,pending]
  have bad (rev : List Bytes) : feed (.scanning rev []) [13,b] = .failed := by
    simp [feed,step,h]
  rw [bad,fail]
  rfl

end Trailers
#print axioms Trailers.roundTrip
#print axioms Trailers.hidden
#print axioms Trailers.badEnding
