import Std
namespace Handoff
abbrev Bytes := List UInt8

-- Start after the start line has been validated. Each header field must
-- occupy a nonempty line. This layer checks delimiters, not field grammar.
inductive Phase where
  | start | text | cr | blankCR | detached | failed
  deriving DecidableEq, Repr

def step : Phase → UInt8 → Phase
  | .start, 13 => .blankCR
  | .text, 13 => .cr
  | .start, 10 | .text, 10 => .failed
  | .start, _ | .text, _ => .text
  | .cr, 10 => .start
  | .blankCR, 10 => .detached
  | .cr, _ | .blankCR, _ | .failed, _ => .failed
  | .detached, _ => .detached

-- The output is the ordered trace delivered to the new owner.
def feed (q : Phase) : Bytes → Phase × Bytes
  | [] => (q,[])
  | b :: bs =>
    let next := feed (step q b) bs
    if q == .detached then (next.1,b :: next.2) else next

theorem segmentation (q : Phase) (a b : Bytes) :
    feed q (a ++ b) =
      let x := feed q a
      let y := feed x.1 b
      (y.1,x.2 ++ y.2) := by
  induction a generalizing q with
  | nil => simp [feed]
  | cons c cs ih =>
    simp only [List.cons_append,feed,ih]
    split <;> simp

theorem detachedBytes (suffix : Bytes) : feed .detached suffix = (.detached,suffix) := by
  induction suffix <;> simp_all [feed,step]

theorem terminal (suffix : Bytes) : feed .failed suffix = (.failed,[]) := by
  induction suffix <;> simp_all [feed,step]

def Clean (line : Bytes) := ∀ c ∈ line, c ≠ 13 ∧ c ≠ 10

theorem inlineText (line : Bytes) (h : Clean line) :
    feed .text line = (.text,[]) := by
  induction line with
  | nil => rfl
  | cons b bs ih =>
    simp only [Clean,List.forall_mem_cons] at h
    have next : step .text b = .text := by
      unfold step
      split <;> simp_all
    simpa [feed,next] using ih h.2

structure Field where
  line : Bytes
  clean : Clean line
  nonempty : line ≠ []

def fieldBlock : List Field → Bytes
  | [] => [13,10]
  | x :: xs => x.line ++ [13,10] ++ fieldBlock xs

theorem oneLine (f : Field) :
    feed .start (f.line ++ [13,10]) = (.start,[]) := by
  obtain ⟨line,h,ne⟩ := f
  cases line with
  | nil => contradiction
  | cons b bs =>
    simp only [Clean,List.forall_mem_cons] at h
    have next : step .start b = .text := by
      unfold step
      split <;> simp_all
    simp only [segmentation,feed,next,inlineText bs h.2]
    rfl

theorem headOnly (xs : List Field) : feed .start (fieldBlock xs) = (.detached,[]) := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp only [fieldBlock,segmentation .start (x.line ++ [13,10]),oneLine,ih]; rfl

theorem boundary (fields : List Field) (payload : Bytes) :
    feed .start (fieldBlock fields ++ payload) = (.detached,payload) := by
  rw [segmentation]
  simp [headOnly,detachedBytes]

theorem splitBlank (later : Bytes) :
    feed .start [13] = (.blankCR,[]) ∧
    feed .start (13 :: 10 :: later) = (.detached,later) := by
  exact ⟨rfl,boundary [] later⟩

theorem badEnding (b : UInt8) (later : Bytes) (h : b ≠ 10) :
    feed .start (13 :: b :: later) = (.failed,[]) := by
  have bad : step .blankCR b = .failed := by
    unfold step
    split <;> simp_all
  change feed .blankCR (b :: later) = _
  simp [feed,bad,terminal]

end Handoff
#print axioms Handoff.segmentation
#print axioms Handoff.boundary
#print axioms Handoff.badEnding
