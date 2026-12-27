import SplitLine
import RequestLineIL
import SessionPaths

/-! From the bytes on the wire to the first handler call in the C# server.

verification/head_reads.py exports every instruction of Wire.Session with its
successors, including the ways an exception can go. This file walks that graph.
It covers one request. A step back to the entry starts the next one.

The published cases are CVE-2022-35256 and CVE-2023-30589, where llhttp ended a
header line at something other than CRLF. Assumptions: evidence/HEAD-PATHS.md. -/
namespace HeadPaths
open StrictLine SessionPaths

def cap : Nat := SessionPaths.lineBytes

structure Machine where
  pc : Nat
  buf : Bytes
  later : List Bytes
  line : Bytes
  raw : Bytes
  seen : List Bytes

def rest (m : Machine) : Bytes := m.buf ++ m.later.flatten

-- RequestSeparators throws unless the compiled split succeeds.
def parses (l : Bytes) : Prop := RequestLineIL.execute (l.map UInt8.ofFin) ≠ none
instance (l : Bytes) : Decidable (parses l) := by unfold parses; infer_instance

def search {α : Type} (pc : Nat) : Tree α → Option α
  | .leaf => none
  | .node l key v r => if pc = key then some v else if pc < key then search pc l else search pc r
def every {α : Type} (f : α → Bool) : Tree α → Bool
  | .leaf => true
  | .node l _ v r => every f l && f v && every f r

theorem search_every {α : Type} {f : α → Bool} {t : Tree α} {pc : Nat} {v : α}
    (all : every f t = true) (h : search pc t = some v) : f v = true := by
  induction t with
  | leaf => cases h
  | node l key w r left right =>
    simp only [every, Bool.and_eq_true] at all
    unfold search at h
    split at h
    · cases h; exact all.1.2
    · split at h
      · exact left all.1.1 h
      · exact right all.2 h

def find (pc : Nat) : Option Row := search pc rows
def note (pc : Nat) : Option Nat := search pc notes

def Has (pc : Nat) (kind : Kind) (next raise : List Nat) : Prop :=
  find pc = some ⟨pc, kind, next, raise⟩

-- One instruction, or one awaited read with the store of its result. Both sides
-- of a branch are possible, except where it tests a line we know.
inductive Step : Machine → Machine → Prop
  | plain {m n r t} : Has m.pc .plain n r → t ∈ n → t ≠ entry → Step m { m with pc := t }
  | raise {m k n r t b l} : Has m.pc k n r → t ∈ r → t ≠ entry →
      Step m { m with pc := t, buf := b, later := l }
  | ready {m n r t} : Has m.pc .fill n r → t ∈ n → t ≠ entry → m.buf ≠ [] → Step m { m with pc := t }
  | fill {m n r t c cs} : Has m.pc .fill n r → t ∈ n → t ≠ entry → m.buf = [] → m.later = c :: cs →
      Step m { m with pc := t, buf := c, later := cs }
  | first {m n r t l b c} : Has m.pc .readLine n r → t ∈ n → t ≠ entry →
      SplitLine.Reads cap m.buf m.later l b c →
      Step m { pc := t, buf := b, later := c, line := l, raw := m.raw, seen := m.seen ++ [l] }
  | field {m n r t l b c} : Has m.pc .readField n r → t ∈ n → t ≠ entry →
      SplitLine.Reads cap m.buf m.later l b c →
      Step m { pc := t, buf := b, later := c, line := m.line, raw := l, seen := m.seen ++ [l] }
  | lineEmpty {m e n r} : Has m.pc .testLine [e, n] r → m.line = [] → e ≠ entry → Step m { m with pc := e }
  | lineFull {m e n r} : Has m.pc .testLine [e, n] r → m.line ≠ [] → n ≠ entry → Step m { m with pc := n }
  | rawEmpty {m e n r} : Has m.pc .testField [e, n] r → m.raw = [] → e ≠ entry → Step m { m with pc := e }
  | rawFull {m e n r} : Has m.pc .testField [e, n] r → m.raw ≠ [] → n ≠ entry → Step m { m with pc := n }
  | parse {m n r t} : Has m.pc .parse n r → t ∈ n → t ≠ entry → parses m.line → Step m { m with pc := t }
  | handler {m n r t} : Has m.pc .handler n r → t ∈ n → t ≠ entry → Step m { m with pc := t }

inductive Path : Machine → Machine → Prop
  | here {m} : Path m m
  | step {a b c} : Path a b → Step b c → Path a c

-- What the instructions before a point have established.
inductive Phase where
  | start | first | blank | either | head | pending | complete | failed
  deriving DecidableEq

def phase : Nat → Option Phase
  | 0 => some .start | 1 => some .first | 2 => some .blank | 3 => some .either
  | 4 => some .head | 5 => some .pending | 6 => some .complete | 7 => some .failed
  | _ => none

def at_ (pc : Nat) : Option Phase := (note pc).bind phase

-- A line after which reading may go on. RFC 9112 §2.2 lets us skip one empty line.
def lead (pre : List Bytes) : Prop := pre = [] ∨ pre = [[]]
def headLines (ls : List Bytes) : Prop :=
  ∃ pre l fs, lead pre ∧ ls = pre ++ l :: fs ∧ parses l ∧ ∀ f ∈ fs, f ≠ []

def Holds (m : Machine) : Phase → Prop
  | .start => m.seen = []
  | .first => m.seen = [m.line]
  | .blank => m.seen = [[]]
  | .either => ∃ pre, lead pre ∧ m.seen = pre ++ [m.line]
  | .head => headLines m.seen
  | .pending => ∃ ls, headLines ls ∧ m.seen = ls ++ [m.raw]
  | .complete => ∃ ls, headLines ls ∧ m.seen = ls ++ [[]]
  | .failed => True

-- The phase an instruction leaves behind when it succeeds.
def after : Kind → Phase → Option Phase
  | .plain, p | .fill, p => some p
  | .readLine, .start => some .first
  | .readLine, .blank => some .either
  | .readField, .head => some .pending
  | .parse, .either => some .head
  | .handler, .complete => some .complete
  | _, _ => none

def fits (t : Nat) (p : Phase) : Bool :=
  t == entry || match at_ t with
    | some q => q == p || q == .failed || (p == .first && q == .either)
    | none => false

def failing (t : Nat) : Bool := t == entry || at_ t == some .failed

def rowOk (row : Row) : Bool :=
  match at_ row.pc with
  | none => true
  | some p => row.raise.all failing && match row.kind, row.next with
    | .testLine, [e, n] => p == .first && fits e .blank && fits n .either
    | .testField, [e, n] => p == .pending && fits e .complete && fits n .head
    | .testLine, _ | .testField, _ => false
    | k, next => match after k p with
      | some q => next.all (fits · q)
      | none => false

theorem checked : every rowOk rows = true := by decide +kernel
theorem opened : at_ entry = some .start := by decide +kernel

def render (ls : List Bytes) : Bytes := (ls.map (· ++ [13, 10])).flatten
def content (ls : List Bytes) : Prop := ∀ l ∈ ls, l.length ≤ cap ∧ ∀ b ∈ l, allowed b

def Inv (src : Bytes) (m : Machine) : Prop :=
  ∃ p, at_ m.pc = some p ∧ Holds m p ∧
    (p ≠ .failed → src = render m.seen ++ rest m ∧ content m.seen)

theorem found {pc : Nat} {k : Kind} {n r : List Nat} (h : Has pc k n r) : rowOk ⟨pc, k, n, r⟩ = true :=
  search_every checked h

private theorem moved {src : Bytes} {m : Machine} {t : Nat} {p : Phase} (ok : fits t p = true)
    (ne : t ≠ entry) (pc : m.pc = t) (holds : Holds m p)
    (eq : p ≠ .failed → src = render m.seen ++ rest m ∧ content m.seen) : Inv src m := by
  unfold fits at ok
  simp only [Bool.or_eq_true, beq_iff_eq, ne, false_or] at ok
  split at ok
  next q note =>
    simp only [Bool.or_eq_true, Bool.and_eq_true, beq_iff_eq] at ok
    rcases ok with (h | h) | ⟨h, k⟩
    · subst h; exact ⟨q, by rw [pc, note], holds, eq⟩
    · subst h; exact ⟨.failed, by rw [pc, note], trivial, fun f => absurd rfl f⟩
    · subst h; subst k
      exact ⟨.either, by rw [pc, note], ⟨[], .inl rfl, by simpa [Holds] using holds⟩, fun _ => eq (by decide)⟩
  next => cases ok

theorem read_rest {src : Bytes} {seen : List Bytes} {buf l b : Bytes} {later c : List Bytes}
    (h : SplitLine.Reads cap buf later l b c)
    (eq : src = render seen ++ (buf ++ later.flatten) ∧ content seen) :
    src = render (seen ++ [l]) ++ (b ++ c.flatten) ∧ content (seen ++ [l]) := by
  obtain ⟨cut, bound, valid⟩ := SplitLine.exact h
  refine ⟨by rw [eq.1, cut]; simp [render], fun x hx => ?_⟩
  rcases List.mem_append.mp hx with h | h
  · exact eq.2 x h
  · rw [List.mem_singleton.mp h]; exact ⟨bound, valid⟩

theorem keeps {src : Bytes} {a b : Machine} (inv : Inv src a) (s : Step a b) : Inv src b := by
  obtain ⟨p, note, holds, eq⟩ := inv
  cases s with
  | plain h t e =>
    have ok := found h
    simp only [rowOk, note, after, Bool.and_eq_true, List.all_eq_true] at ok
    exact moved (ok.2 _ t) e rfl (by cases p <;> exact holds) eq
  | raise h t e =>
    have ok := found h
    simp only [rowOk, note, Bool.and_eq_true, List.all_eq_true, failing, Bool.or_eq_true, beq_iff_eq] at ok
    exact ⟨.failed, (ok.1 _ t).resolve_left e, trivial, fun f => absurd rfl f⟩
  | ready h t e =>
    have ok := found h
    simp only [rowOk, note, after, Bool.and_eq_true, List.all_eq_true] at ok
    exact moved (ok.2 _ t) e rfl (by cases p <;> exact holds) eq
  | fill h t e empty more =>
    have ok := found h
    simp only [rowOk, note, after, Bool.and_eq_true, List.all_eq_true] at ok
    refine moved (ok.2 _ t) e rfl (by cases p <;> exact holds) fun f => ?_
    have := eq f
    simpa [rest, empty, more] using this
  | first h t e got =>
    have ok := found h
    cases p <;> simp only [rowOk, note, after, Bool.and_eq_true, List.all_eq_true] at ok <;>
      (try exact absurd ok.2 Bool.false_ne_true) <;>
        (refine moved (ok.2 _ t) e rfl ?_ fun _ => read_rest got (eq (by decide))
         simp only [Holds] at holds ⊢
         simp [holds, lead])
  | field h t e got =>
    have ok := found h
    cases p <;> simp only [rowOk, note, after, Bool.and_eq_true, List.all_eq_true] at ok <;>
      (try exact absurd ok.2 Bool.false_ne_true) <;>
        (refine moved (ok.2 _ t) e rfl ?_ fun _ => read_rest got (eq (by decide))
         exact ⟨_, holds, rfl⟩)
  | lineEmpty h z e =>
    have ok := found h
    simp only [rowOk, note, Bool.and_eq_true, beq_iff_eq] at ok
    obtain ⟨_, ⟨rfl, ok⟩, _⟩ := ok
    exact moved ok e rfl (by simp only [Holds] at holds ⊢; rw [holds, z]) fun _ => eq (by decide)
  | lineFull h z e =>
    have ok := found h
    simp only [rowOk, note, Bool.and_eq_true, beq_iff_eq] at ok
    obtain ⟨_, ⟨rfl, _⟩, ok⟩ := ok
    exact moved ok e rfl ⟨[], .inl rfl, holds⟩ fun _ => eq (by decide)
  | rawEmpty h z e =>
    have ok := found h
    simp only [rowOk, note, Bool.and_eq_true, beq_iff_eq] at ok
    obtain ⟨_, ⟨rfl, ok⟩, _⟩ := ok
    obtain ⟨ls, good, all⟩ := holds
    exact moved ok e rfl ⟨ls, good, by rw [← z]; exact all⟩ fun _ => eq (by decide)
  | rawFull h z e =>
    have ok := found h
    simp only [rowOk, note, Bool.and_eq_true, beq_iff_eq] at ok
    obtain ⟨_, ⟨rfl, _⟩, ok⟩ := ok
    obtain ⟨ls, ⟨pre, l, fs, blank, split, parsed, full⟩, all⟩ := holds
    refine moved ok e rfl ⟨pre, l, fs ++ [a.raw], blank, by rw [all, split]; simp, parsed, ?_⟩
      fun _ => eq (by decide)
    intro f hf
    rcases List.mem_append.mp hf with h | h
    · exact full f h
    · rw [List.mem_singleton.mp h]; exact z
  | parse h t e parsed =>
    have ok := found h
    cases p <;> simp only [rowOk, note, after, Bool.and_eq_true, List.all_eq_true] at ok <;>
      (try exact absurd ok.2 Bool.false_ne_true) <;>
        (obtain ⟨pre, blank, all⟩ := holds
         exact moved (ok.2 _ t) e rfl ⟨pre, a.line, [], blank, all, parsed, by simp⟩
           fun _ => eq (by decide))
  | handler h t e =>
    have ok := found h
    cases p <;> simp only [rowOk, note, after, Bool.and_eq_true, List.all_eq_true] at ok <;>
      (try exact absurd ok.2 Bool.false_ne_true) <;> exact moved (ok.2 _ t) e rfl holds eq

def handlerPc (pc : Nat) : Prop := ∃ n r, Has pc .handler n r

/-- Every request that reaches a handler has this head, whatever the client sent
and however the network cut it: at most one empty line, a request line that
splits in three, nonempty field lines and one empty line, each ended by CRLF. -/
theorem handled {src : Bytes} {m n : Machine} (begins : m.pc = entry) (fresh : m.seen = [])
    (wire : rest m = src) (path : Path m n) (call : handlerPc n.pc) :
    ∃ pre l fs, lead pre ∧ parses l ∧ (∀ f ∈ fs, f ≠ []) ∧
      content (pre ++ l :: fs ++ [[]]) ∧ src = render (pre ++ l :: fs ++ [[]]) ++ rest n := by
  have inv : Inv src n := by
    clear call
    induction path with
    | here => exact ⟨.start, by rw [begins, opened], fresh, fun _ => by simp [fresh, render, content, wire]⟩
    | step _ s ih => exact keeps ih s
  obtain ⟨p, note, holds, eq⟩ := inv
  obtain ⟨_, _, h⟩ := call
  have ok := found h
  cases p <;> simp only [rowOk, note, after, Bool.and_eq_true] at ok <;>
    (try exact absurd ok.2 Bool.false_ne_true) <;>
    (obtain ⟨ls, ⟨pre, l, fs, blank, split, parsed, full⟩, all⟩ := holds
     obtain ⟨cut, valid⟩ := eq (by decide)
     rw [all, split] at cut valid
     exact ⟨pre, l, fs, blank, parsed, full, valid, cut⟩)

-- Every CR is followed by LF, and every LF follows a CR.
def crlfOnly : Bytes → Bool
  | [] => true
  | a :: rest =>
    if a = 13 then match rest with
      | b :: more => b == 10 && crlfOnly more
      | [] => false
    else a != 10 && crlfOnly rest

private theorem lineOnly (l more : Bytes) (valid : ∀ b ∈ l, allowed b) (ok : crlfOnly more = true) :
    crlfOnly (l ++ 13 :: 10 :: more) = true := by
  induction l with
  | nil => simp [crlfOnly, ok]
  | cons b l ih =>
    have here := valid b (by simp)
    have cr : b ≠ 13 := by rintro rfl; revert here; decide
    have lf : b ≠ 10 := by rintro rfl; revert here; decide
    rw [List.cons_append, crlfOnly.eq_def]
    simp [cr, lf, ih fun x hx => valid x (by simp [hx])]

theorem renderOnly (ls : List Bytes) (valid : content ls) : crlfOnly (render ls) = true := by
  induction ls with
  | nil => rfl
  | cons l ls ih =>
    have := lineOnly l (render ls) (valid l (by simp)).2 (ih fun x hx => valid x (by simp [hx]))
    simpa [render] using this

/-- CVE-2022-35256 and CVE-2023-30589. No handler runs for a head with a bare LF
or a bare CR in it. The head is everything the server consumed before the call. -/
theorem noBareLineEnd {src : Bytes} {m n : Machine} (begins : m.pc = entry) (fresh : m.seen = [])
    (wire : rest m = src) (path : Path m n) (call : handlerPc n.pc) :
    ∃ head, src = head ++ rest n ∧ head ≠ [] ∧ crlfOnly head = true := by
  obtain ⟨pre, l, fs, _, _, _, valid, cut⟩ := handled begins fresh wire path call
  exact ⟨_, cut, by simp [render], renderOnly _ valid⟩

/-! The theorems above would hold for a model that never reaches a handler.
Replay one request along the exported paths to every handler call. -/

def act (m : Machine) (t : Nat) : Option Machine :=
  match find m.pc with
  | none => none
  | some row =>
    if row.pc = m.pc ∧ t ∈ row.next ∧ t ≠ entry then match row.kind, row.next with
      | .plain, _ | .handler, _ => some { m with pc := t }
      | .fill, _ => if m.buf ≠ [] then some { m with pc := t } else none
      | .parse, _ => if parses m.line then some { m with pc := t } else none
      | .testLine, [e, n] => if (m.line = [] ∧ t = e) ∨ (m.line ≠ [] ∧ t = n) then some { m with pc := t } else none
      | .testField, [e, n] => if (m.raw = [] ∧ t = e) ∨ (m.raw ≠ [] ∧ t = n) then some { m with pc := t } else none
      | .readLine, _ => if m.buf = [] then none else match BufferedLine.probe cap m.buf with
        | some (l, b) => some { m with pc := t, buf := b, line := l, seen := m.seen ++ [l] }
        | none => none
      | .readField, _ => if m.buf = [] then none else match BufferedLine.probe cap m.buf with
        | some (l, b) => some { m with pc := t, buf := b, raw := l, seen := m.seen ++ [l] }
        | none => none
      | _, _ => none
    else none

theorem act_step {m n : Machine} {t : Nat} (h : act m t = some n) : Step m n := by
  unfold act at h
  split at h
  · cases h
  next row got =>
    obtain ⟨pc, kind, next, raise⟩ := row
    dsimp only at h
    split at h
    next all =>
      obtain ⟨same, ok⟩ := all
      subst same
      have has : Has m.pc kind next raise := got
      split at h
      · cases h; exact .plain has ok.1 ok.2
      · cases h; exact .handler has ok.1 ok.2
      · split at h
        next full => cases h; exact .ready has ok.1 ok.2 full
        next => cases h
      · split at h
        next good => cases h; exact .parse has ok.1 ok.2 good
        next => cases h
      · split at h
        next which =>
          cases h
          rcases which with ⟨z, rfl⟩ | ⟨z, rfl⟩
          · exact .lineEmpty has z ok.2
          · exact .lineFull has z ok.2
        next => cases h
      · split at h
        next which =>
          cases h
          rcases which with ⟨z, rfl⟩ | ⟨z, rfl⟩
          · exact .rawEmpty has z ok.2
          · exact .rawFull has z ok.2
        next => cases h
      · split at h
        · cases h
        next full =>
          split at h
          next hit => cases h; exact .first has ok.1 ok.2 (.buffered full hit)
          next => cases h
      · split at h
        · cases h
        next full =>
          split at h
          next hit => cases h; exact .field has ok.1 ok.2 (.buffered full hit)
          next => cases h
      · cases h
    next => cases h

def walk : Machine → List Nat → Option Machine
  | m, [] => some m
  | m, t :: ts => (act m t).bind (walk · ts)

theorem walk_path {start m n : Machine} {ts : List Nat} (before : Path start m)
    (h : walk m ts = some n) : Path start n := by
  induction ts generalizing m with
  | nil => cases h; exact before
  | cons t ts ih =>
    obtain ⟨k, one, more⟩ := Option.bind_eq_some.mp h
    exact ih (.step before (act_step one)) more

-- GET / HTTP/1.1, Host: a, in one read.
def sample : Machine :=
  { pc := entry, later := [], line := [], raw := [], seen := [],
    buf := [71,69,84,32,47,32,72,84,84,80,47,49,46,49,13,10,72,111,115,116,58,32,97,13,10,13,10] }

def lands (ts : List Nat) (pc : Nat) : Bool :=
  match walk sample ts with
  | some n => n.pc == pc && n.seen.length == 3
  | none => false

-- The list of handler calls is complete, and is not taken from the extractor.
def listed (row : Row) : Bool := (row.kind == .handler) == handlers.contains row.pc
theorem complete : every listed rows = true ∧ handlers ≠ [] := by decide +kernel

set_option maxRecDepth 20000 in
theorem replayed : samples.length = handlers.length ∧
    (samples.zip handlers).all (fun p => lands p.1 p.2) = true := by decide +kernel

/-- The model reaches every handler call of Session, so `handled` is not empty. -/
theorem reached {ts : List Nat} {pc : Nat} (h : (ts, pc) ∈ samples.zip handlers) :
    ∃ n, Path sample n ∧ n.pc = pc := by
  have ok := List.all_eq_true.mp replayed.2 _ h
  unfold lands at ok
  split at ok
  next n got => exact ⟨n, walk_path .here got, by simp at ok; exact ok.1⟩
  next => cases ok

end HeadPaths
#print axioms HeadPaths.checked
#print axioms HeadPaths.handled
#print axioms HeadPaths.noBareLineEnd
#print axioms HeadPaths.reached
