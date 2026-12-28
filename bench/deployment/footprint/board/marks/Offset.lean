import Std

namespace BoardOffset

-- Assume correctly paired GETs and one constant server-minus-client offset
-- in common ticks. The write *return* may follow the client's reply check.
structure Get where
  start : Int
  checked : Int
  firstInput : Int
  beforeWrite : Int

def causal (q : Get) (x : Int) : Prop :=
  q.start + x ≤ q.firstInput ∧ q.beforeWrite ≤ q.checked + x

def bounds (q : Get) := (q.beforeWrite - q.checked, q.firstInput - q.start)

theorem single (q : Get) (x : Int) :
    causal q x ↔ (bounds q).1 ≤ x ∧ x ≤ (bounds q).2 := by
  unfold causal bounds
  omega

-- Start with the first GET's bounds, then intersect each remaining pair.
def intersect (initial : Int × Int) : List Get → Int × Int
  | [] => initial
  | q :: qs =>
    let rest := intersect initial qs
    (max (bounds q).1 rest.1, min (bounds q).2 rest.2)

theorem common (first : Get) (qs : List Get) (x : Int) :
    let p := intersect (bounds first) qs
    p.1 ≤ x ∧ x ≤ p.2 ↔ ∀ q ∈ first :: qs, causal q x := by
  induction qs with
  | nil => simp [intersect, single]
  | cons q qs ih =>
    simp only [intersect, List.forall_mem_cons, Int.max_le, Int.le_min, single] at *
    constructor
    · rintro ⟨⟨l, a⟩, r, b⟩
      obtain ⟨head, tail⟩ := ih.mp ⟨a, b⟩
      exact ⟨head, ⟨l, r⟩, tail⟩
    · rintro ⟨head, ⟨l, r⟩, tail⟩
      obtain ⟨a, b⟩ := ih.mpr ⟨head, tail⟩
      exact ⟨⟨l, a⟩, r, b⟩

def hit (d x t : Int) : Nat := if t ≤ d + x then 1 else 0

theorem later (d t lo hi : Int) (h : lo ≤ hi) : hit d lo t ≤ hit d hi t := by
  unfold hit
  repeat' split
  all_goals omega

-- Counts ties inclusively. Ordered marks make the count a prefix length.
def stage (d f dispatch w resumed x : Int) :=
  hit d x f + hit d x dispatch + hit d x w + hit d x resumed

theorem stable (d f dispatch w resumed lo x hi : Int)
    (left : lo ≤ x) (right : x ≤ hi)
    (same : stage d f dispatch w resumed lo = stage d f dispatch w resumed hi) :
    stage d f dispatch w resumed x = stage d f dispatch w resumed lo := by
  have mono : ∀ a b, a ≤ b → stage d f dispatch w resumed a ≤ stage d f dispatch w resumed b :=
    fun a b h => Nat.add_le_add (Nat.add_le_add
      (Nat.add_le_add (later d f a b h) (later d dispatch a b h))
      (later d w a b h)) (later d resumed a b h)
  have := mono lo x left
  have := mono x hi right
  omega

end BoardOffset

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [lo, hi, d, f, dispatch, w, resumed] := words.mapM String.toInt?
      | throw (IO.userError "expected low high deadline first dispatch write return")
    unless lo ≤ hi ∧ f ≤ dispatch ∧ dispatch ≤ w ∧ w ≤ resumed do
      throw (IO.userError "invalid clock bounds or server marks")
    let stage := BoardOffset.stage d f dispatch w resumed
    IO.println (if stage lo == stage hi then stage lo else 5)
