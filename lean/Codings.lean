import Policy
namespace Codings

inductive Token where
  | other | chunk
  deriving DecidableEq
inductive State where
  | start | plain | finalChunk | nonfinal | duplicate
  deriving DecidableEq, Repr

def step : State → Token → State
  | .duplicate, _ => .duplicate
  | .start, .other | .plain, .other => .plain
  | .start, .chunk | .plain, .chunk => .finalChunk
  | _, .chunk => .duplicate
  | _, .other => .nonfinal

def scan (s : State) (xs : List Token) := xs.foldl step s

-- Specification counts all occurrences, then looks at the last element.
def classify (count : Nat) (last : Option Token) : State :=
  match count,last with
  | 0,none => .start
  | 0,_ => .plain
  | 1,some .chunk => .finalChunk
  | 1,_ => .nonfinal
  | _,_ => .duplicate

def spec (xs : List Token) := classify (xs.count .chunk) xs.getLast?

theorem appendOne (xs : List Token) (t : Token) :
    step (spec xs) t = spec (xs ++ [t]) := by
  simp only [spec,List.count_append,List.getLast?_append,List.getLast?_singleton]
  generalize xs.getLast? = last
  generalize xs.count Token.chunk = n
  cases n with
  | zero => cases last <;> cases t <;> rfl
  | succ n =>
    cases n with
    | zero => cases last with
      | none => cases t <;> rfl
      | some e => cases e <;> cases t <;> rfl
    | succ n => cases t <;> rfl

theorem refine (prior more : List Token) :
    scan (spec prior) more = spec (prior ++ more) := by
  induction more generalizing prior with
  | nil => simp [scan]
  | cons t ts ih =>
    change scan (step (spec prior) t) ts = _
    rw [appendOne,ih,List.append_assoc]
    rfl

def fields (lines : List (List Token)) :=
  lines.foldl scan State.start

theorem ordered (lines : List (List Token)) :
    fields lines = spec lines.flatten := by
  have h (s : State) (ls : List (List Token)) :
      ls.foldl scan s = scan s ls.flatten := by
    induction ls generalizing s with
    | nil => rfl
    | cons l ls ih => simp [ih,scan,List.foldl_append]
  rw [fields,h]
  simpa using refine [] lines.flatten

theorem chunkIff (ls : List (List Token)) :
    fields ls = .finalChunk ↔
      ls.flatten.count .chunk = 1 ∧ ls.flatten.getLast? = some .chunk := by
  rw [ordered,spec]
  generalize ls.flatten.getLast? = last
  generalize ls.flatten.count Token.chunk = n
  cases n with
  | zero => cases last <;> simp [classify]
  | succ n =>
    cases n with
    | zero => cases last with
      | none => simp [classify]
      | some t => cases t <;> simp [classify]
    | succ n => simp [classify]

def transfer : State → Wire.Transfer
  | .start => .absent
  | .plain | .nonfinal => .other
  | .finalChunk => .chunked
  | .duplicate => .invalid

theorem duplicateReject (ls : List (List Token)) (many : ls.flatten.count .chunk ≥ 2)
    (cl : Wire.Length) :
    Wire.decide .request (transfer (fields ls)) cl = .reject := by
  rw [ordered,spec]
  generalize ls.flatten.count Token.chunk = n at *
  obtain ⟨k,h⟩ := Nat.exists_eq_add_of_le many
  rw [h,Nat.add_comm]
  cases cl <;> rfl

theorem requestBoundary (ls : List (List Token)) :
    Wire.decide .request (transfer (fields ls)) .absent = .chunks ↔
      ls.flatten.count .chunk = 1 ∧ ls.flatten.getLast? = some .chunk := by
  rw [← chunkIff]
  cases fields ls <;> decide

theorem nonFinal :
    Wire.decide .request (transfer .nonfinal) .absent = .reject ∧
    Wire.decide .response (transfer .nonfinal) .absent = .eof := by decide

end Codings
#print axioms Codings.ordered
#print axioms Codings.requestBoundary
#print axioms Codings.duplicateReject

namespace Codings
def index : State → Nat
  | .start => 0 | .plain => 1 | .finalChunk => 2 | .nonfinal => 3 | .duplicate => 4
def column : Token → Nat
  | .other => 0 | .chunk => 1
def states := [State.start,.plain,.finalChunk,.nonfinal,.duplicate]
def cells := states.flatMap fun s => [index (step s .other),index (step s .chunk)]
theorem tableCorrect (s : State) (t : Token) :
    cells[index s * 2 + column t]? = some (index (step s t)) := by
  cases s <;> cases t <;> rfl
end Codings
