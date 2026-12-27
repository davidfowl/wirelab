import BufferedLine
import ReadMoreBytes

/-! The C# reader between the socket and one line (Wire.ReadLineBytes, ReadMore
and Fill). verification/head_reads.py matches every instruction of the four
methods and exports the one literal this proof depends on. The model follows
the instructions in order. `later` holds what each further socket read returns. -/
namespace SplitLine
open StrictLine StrictLineIL BufferedLine

-- LineStops.IndexOfAny, with a negative result on a miss.
def firstStop (xs : Bytes) : Int :=
  if (xs.takeWhile text).length = xs.length then -1 else (xs.takeWhile text).length

structure Loop where
  rev : Bytes
  cr : Bool
  stop : Int
  buf : Bytes
  later : List Bytes

-- How many buffered bytes the stop index says are content.
def span (stop : Int) (buf : Bytes) : Nat := if stop < 0 then buf.length else stop.toNat

inductive Out where
  | next (s : Loop)
  | line (content buf : Bytes) (later : List Bytes)
  | fail

-- Read again only with nothing buffered. Reading zero bytes throws in Fill.
def refill (s : Loop) : Option Loop :=
  match s.buf, s.later with
  | [], [] => none
  | [], c :: cs => if c = [] then none else some { s with
      buf := c, later := cs, stop := if s.cr ∨ c.length = 1 then 0 else firstStop c }
  | _, _ => some s

def copy (cap : Nat) (s : Loop) : Loop :=
  let run := min (span s.stop s.buf) (cap - s.rev.length)
  { s with rev := (s.buf.take run).reverse ++ s.rev, buf := s.buf.drop run }

def byte (cap : Nat) (s : Loop) : Out :=
  match s.buf with
  | [] => .fail
  | b :: rest =>
    match compiled b s.cr with
    | 1 => if s.rev.length < cap then .next { s with rev := b :: s.rev, buf := rest } else .fail
    | 2 => .next { s with cr := true, stop := ReadMoreBytes.stopAfterCR, buf := rest }
    | 3 => .line s.rev.reverse rest s.later
    | _ => .fail

def pass (cap : Nat) (s : Loop) : Out :=
  if s.stop ≠ 0 ∧ s.rev.length < cap then
    let t := copy cap s
    if t.buf = [] then .next t else byte cap t
  else byte cap s

def iterate (cap : Nat) (s : Loop) : Out :=
  match refill s with
  | none => .fail
  | some t => pass cap t

def state (s : Loop) : State := if s.cr then .cr s.rev else .scan s.rev
def value (cap : Nat) (s : Loop) : State := feed compiled cap (state s) (s.buf ++ s.later.flatten)

-- A nonzero stop must be the end of the checked run, and never follows a CR.
def Good (cap : Nat) (s : Loop) : Prop :=
  s.rev.length ≤ cap ∧ (s.buf ≠ [] → s.stop ≠ 0 →
    s.cr = false ∧ span s.stop s.buf = (s.buf.takeWhile text).length)

theorem afterCR : ReadMoreBytes.stopAfterCR = 0 := by rfl

private theorem spanFirst (xs : Bytes) : span (firstStop xs) xs = (xs.takeWhile text).length := by
  unfold span firstStop
  split <;> split <;> omega

theorem started (cap : Nat) (buf : Bytes) (later : List Bytes) :
    Good cap ⟨[], false, firstStop buf, buf, later⟩ :=
  ⟨by simp, fun _ _ => ⟨rfl, spanFirst buf⟩⟩

private theorem refilled {cap : Nat} {s t : Loop} (good : Good cap s) (h : refill s = some t) :
    Good cap t ∧ value cap t = value cap s ∧ t.buf ≠ [] := by
  obtain ⟨rev, cr, stop, buf, later⟩ := s
  unfold refill at h
  match buf, later with
  | [], [] => simp at h
  | [], c :: cs =>
    dsimp only at h
    split at h
    · simp at h
    next full =>
      cases h
      refine ⟨⟨good.1, fun _ nz => ?_⟩, by simp [value, state], full⟩
      dsimp only at nz ⊢
      split at nz
      · exact absurd rfl nz
      next free =>
        rw [if_neg free]
        exact ⟨by cases cr <;> simp_all, spanFirst c⟩
  | b :: bs, later => cases h; exact ⟨good, rfl, by simp⟩

-- One byte through the table is one step of the specification.
private theorem byteStep {cap : Nat} {s : Loop} (fits : s.rev.length ≤ cap)
    (stopped : s.stop = 0 ∨ ∀ b rest, s.buf = b :: rest → compiled b s.cr = 1 → ¬ s.rev.length < cap)
    : (∀ t, byte cap s = .next t → Good cap t ∧ value cap t = value cap s) ∧
      (∀ l b c, byte cap s = .line l b c → value cap s = .done l (b ++ c.flatten)) := by
  obtain ⟨rev, cr, stop, buf, later⟩ := s
  have table : compiled = decision := by funext b a; simp [compiled, lookup]
  match buf with
  | [] => simp [byte]
  | b :: rest =>
    have advanced : value cap ⟨rev, cr, stop, b :: rest, later⟩ =
        feed compiled cap (advance compiled cap (state ⟨rev, cr, stop, b :: rest, later⟩) b)
          (rest ++ later.flatten) := rfl
    have bound : ∀ a, decision b a ≤ 3 := by
      intro a; unfold decision classify; cases a <;> simp <;> (repeat' split) <;> omega
    constructor
    · intro t h
      unfold byte at h
      dsimp only at h
      split at h
      next one =>
        split at h
        next room =>
          cases h
          have z : stop = 0 := by
            rcases stopped with z | z
            · exact z
            · exact absurd room (z b rest rfl one)
          have plain : cr = false := by
            cases cr with
            | false => rfl
            | true => rw [table] at one; revert one; unfold decision classify; simp; split <;> simp
          subst plain
          refine ⟨⟨by simpa using room, fun _ nz => absurd z nz⟩, ?_⟩
          rw [advanced]
          have two : compiled b false ≠ 2 := by rw [one]; decide
          simp [state, advance, one, room, value] at *
        next => cases h
      next two =>
        cases h
        have plain : cr = false := by
          cases cr with
          | false => rfl
          | true => rw [table] at two; revert two; unfold decision classify; simp; split <;> simp
        subst plain
        refine ⟨⟨fits, fun _ nz => absurd afterCR nz⟩, ?_⟩
        rw [advanced]
        simp [state, advance, two, value]
      next => cases h
      next => cases h
    · intro l x y h
      unfold byte at h
      dsimp only at h
      split at h
      · split at h <;> cases h
      · cases h
      next three =>
        cases h
        have ended : cr = true := by
          cases cr with
          | true => rfl
          | false => rw [table] at three; revert three; unfold decision classify; simp; (repeat' split) <;> simp
        subst ended
        rw [advanced]
        simp [state, advance, three, StrictLine.done]
      next => cases h

private theorem afterRun (xs : Bytes) :
    xs.drop (xs.takeWhile text).length = xs.dropWhile text := by
  induction xs with
  | nil => rfl
  | cons x xs ih => by_cases h : text x = true <;> simp [h, ih]

private theorem copied {cap : Nat} {s : Loop} (good : Good cap s) (full : s.buf ≠ [])
    (nz : s.stop ≠ 0) :
    (copy cap s).rev.length ≤ cap ∧ value cap (copy cap s) = value cap s ∧
    ∀ b rest, (copy cap s).buf = b :: rest → compiled b (copy cap s).cr = 1 →
      ¬ (copy cap s).rev.length < cap := by
  obtain ⟨rev, cr, stop, buf, later⟩ := s
  obtain ⟨fits, exact⟩ := good
  obtain ⟨plain, width⟩ := exact full nz
  dsimp only at fits plain width nz full
  subst plain
  have run : buf.take (min (span stop buf) (cap - rev.length)) = copiedPrefix cap rev buf := by
    have whole := List.prefix_iff_eq_take.mp (List.takeWhile_prefix text (l := buf))
    rw [width, copiedPrefix, Nat.min_comm, ← List.take_take, ← whole]
  have size : (copiedPrefix cap rev buf).length = min (span stop buf) (cap - rev.length) := by
    rw [copiedPrefix, List.length_take, ← width, Nat.min_comm]
  have rest : buf.drop (min (span stop buf) (cap - rev.length)) =
      buf.drop (copiedPrefix cap rev buf).length := by rw [size]
  have len : ((copiedPrefix cap rev buf).reverse ++ rev).length ≤ cap := by
    rw [List.length_append, List.length_reverse, size]; omega
  simp only [copy, run, rest]
  refine ⟨len, ?_, ?_⟩
  · have same := resumeSame cap rev buf fits
    simp only [value, state, Bool.false_eq_true, if_false]
    rw [StrictLine.split, StrictLine.split, ← same]
    rfl
  · intro b tail cut one room
    rw [List.length_append, List.length_reverse, size] at room
    have all : min (span stop buf) (cap - rev.length) = (buf.takeWhile text).length := by omega
    rw [size, all] at cut
    have dropped : buf.dropWhile text = b :: tail := by
      rw [← cut, afterRun]
    have stopHere : text b = false := by
      have := List.head?_dropWhile_not text buf
      rw [dropped] at this
      simpa using this
    have good : text b = true := by
      rw [textIffAllowed, ← textIff]
      simpa [compiled, lookup] using one
    simp [stopHere] at good

theorem keeps {cap : Nat} {s : Loop} (good : Good cap s) :
    (∀ t, iterate cap s = .next t → Good cap t ∧ value cap t = value cap s) ∧
    (∀ l b c, iterate cap s = .line l b c → value cap s = .done l (b ++ c.flatten)) := by
  unfold iterate
  cases r : refill s with
  | none => simp
  | some u =>
    obtain ⟨g, same, full⟩ := refilled good r
    rw [← same]
    dsimp only
    unfold pass
    by_cases go : u.stop ≠ 0 ∧ u.rev.length < cap
    · obtain ⟨len, val, edge⟩ := copied g full go.1
      rw [if_pos go]
      dsimp only
      split
      next empty =>
        refine ⟨fun t h => ?_, fun _ _ _ h => by cases h⟩
        cases h
        exact ⟨⟨len, fun f => absurd empty f⟩, val⟩
      next =>
        rw [← val]
        exact byteStep len (.inr edge)
    · rw [if_neg go]
      apply byteStep g.1
      by_cases z : u.stop = 0
      · exact .inl z
      · exact .inr fun _ _ _ _ room => go ⟨z, room⟩

inductive Loops (cap : Nat) : Loop → Bytes → Bytes → List Bytes → Prop
  | line {s l b c} : iterate cap s = .line l b c → Loops cap s l b c
  | next {s t l b c} : iterate cap s = .next t → Loops cap t l b c → Loops cap s l b c

theorem loops {cap : Nat} {s : Loop} {l b : Bytes} {c : List Bytes} (run : Loops cap s l b c)
    (good : Good cap s) : value cap s = .done l (b ++ c.flatten) := by
  induction run with
  | line h => exact (keeps good).2 _ _ _ h
  | next h _ ih =>
    obtain ⟨g, same⟩ := (keeps good).1 _ h
    rw [← same]
    exact ih g

-- ReadLineBytes. Try what is buffered, wait once if nothing is, then loop.
inductive Reads (cap : Nat) : Bytes → List Bytes → Bytes → Bytes → List Bytes → Prop
  | buffered {buf later l rest} : buf ≠ [] → probe cap buf = some (l, rest) →
      Reads cap buf later l rest later
  | split {buf later l b c} : buf ≠ [] → probe cap buf = none →
      Loops cap ⟨[], false, firstStop buf, buf, later⟩ l b c → Reads cap buf later l b c
  | wait {chunk later l b c} : chunk ≠ [] → Reads cap chunk later l b c →
      Reads cap [] (chunk :: later) l b c

/-- Whatever the socket reads look like, a returned line is the bytes before the
first CRLF, holds no control byte except TAB, and leaves every later byte. -/
theorem exact {cap : Nat} {buf l b : Bytes} {later c : List Bytes}
    (h : Reads cap buf later l b c) : grammar cap (buf ++ later.flatten) l (b ++ c.flatten) := by
  induction h with
  | buffered _ hit =>
    obtain ⟨eq, bound, valid⟩ := (BufferedLine.hit ..).mp hit
    exact ⟨by rw [eq]; simp, bound, valid⟩
  | split _ _ run =>
    exact (completeIff ..).mp (by simpa [value, state] using loops run (started ..))
  | wait _ _ ih => simpa using ih

end SplitLine
#print axioms SplitLine.afterCR
#print axioms SplitLine.exact
