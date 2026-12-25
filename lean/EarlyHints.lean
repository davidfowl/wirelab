import Std

namespace EarlyHints

-- RFC 9110 §15.2 and RFC 9112 §§6.3, 9.2. One ordered queue, no
-- protocol switch. Each final denotes the entire framed response.
-- Informational sections have no content or trailers. The application
-- supplies each Link value explicitly, even if it repeats an earlier one.
structure Request where
  id : Nat
  method : String
  deriving DecidableEq

inductive Info where
  | grant                        -- 100, already authorized by Expect handling
  | hint (links : List String)   -- 103, RFC 8297
  deriving DecidableEq

inductive Section where
  | interim (info : Info)
  | final (fields : List String)
  deriving DecidableEq

inductive Event where
  | wrote (block : Section)
  | failed (partialBytes : List UInt8)

inductive Stop where
  | ready
  | noRequest
  | limit
  | broken (partialBytes : List UInt8)
  deriving DecidableEq

structure Outcome where
  sent : List (Request × Section)
  pending : List Request
  left : Nat
  stop : Stop
  deriving DecidableEq

def prepend (items : List (Request × Section)) (r : Outcome) : Outcome :=
  { r with sent := items ++ r.sent }

-- Local policy. One finite allowance per exchange, shared with 100.
-- The loop refuses an excess interim before writing its head. Any error
-- response after that refusal belongs to the outer application layer.
-- A failed transport write, in contrast, must never start another status.
def run (cap left : Nat) (queue : List Request) : List Event → Outcome
  | [] => ⟨[], queue, left, .ready⟩
  | .failed bytes :: _ => ⟨[], queue, left, .broken bytes⟩
  | .wrote block :: rest =>
    match queue with
    | [] => ⟨[], [], left, .noRequest⟩
    | q :: qs =>
      match block with
      | .interim i =>
        match left with
        | 0 => ⟨[], queue, 0, .limit⟩
        | n + 1 => prepend [(q, .interim i)] (run cap n queue rest)
      | .final fields => prepend [(q, .final fields)] (run cap cap qs rest)

def writes (is : List Info) := is.map fun i => Event.wrote (.interim i)
def expected (q : Request) (is : List Info) := is.map fun i => (q, Section.interim i)

-- Independent description of a whole interval. Every hint belongs to
-- the same oldest request, in order, without changing any field list.
theorem interval (cap left : Nat) (q : Request) (qs : List Request)
    (is : List Info) (rest : List Event) (fit : is.length ≤ left) :
    run cap left (q :: qs) (writes is ++ rest) =
      prepend (expected q is) (run cap (left - is.length) (q :: qs) rest) := by
  induction is generalizing left with
  | nil => simp [writes, expected, prepend]
  | cons i is ih =>
    cases left with
    | zero => simp at fit
    | succ n =>
      have h : is.length ≤ n := by simpa using fit
      simp only [writes, List.map_cons, List.cons_append, run, List.length_cons,
        Nat.succ_sub_succ_eq_sub] at *
      rw [ih n h]
      simp [prepend, expected]

theorem excess (cap : Nat) (q : Request) (qs : List Request) (is : List Info)
    (extra : Info) (rest : List Event) :
    run cap is.length (q :: qs) (writes is ++ .wrote (.interim extra) :: rest) =
      ⟨expected q is, q :: qs, 0, .limit⟩ := by
  rw [interval _ _ _ _ _ _ (Nat.le_refl _)]
  simp [run, prepend]

-- The API can request any finite sequence of hints after zero or one 100.
def plan (continued : Bool) (hints : List (List String)) : List Info :=
  (if continued then [.grant] else []) ++ hints.map Info.hint

private theorem fits (cap left : Nat) (q : Request) (qs : List Request) (is : List Info) :
    (run cap left (q :: qs) (writes is)).stop = .ready ↔ is.length ≤ left := by
  induction is generalizing left with
  | nil => simp [run, writes]
  | cons i is ih =>
    cases left with
    | zero => simp [run, writes]
    | succ n => simpa [writes, run, prepend] using ih n

theorem allowance (cap : Nat) (continued : Bool) (hints : List (List String))
    (q : Request) (qs : List Request) :
    (run cap cap (q :: qs) (writes (plan continued hints))).stop = .ready ↔
      hints.length + continued.toNat ≤ cap := by
  have count : (plan continued hints).length = hints.length + continued.toNat := by
    cases continued <;> simp [plan, Nat.add_comm]
  rw [fits, count]

-- A partial hint cannot be followed by a complete final or by another
-- response. Any number of attempted later events leave the same observation.
theorem partialStops (cap left : Nat) (q : Request) (qs : List Request)
    (is : List Info) (bytes : List UInt8) (later : List Event) (room : is.length < left) :
    run cap left (q :: qs) (writes is ++ .failed bytes :: later) =
      ⟨expected q is, q :: qs, left - is.length, .broken bytes⟩ := by
  rw [interval _ _ _ _ _ _ (Nat.le_of_lt room)]
  simp [run, prepend]

structure Exchange where
  owner : Request
  infos : List Info
  fields : List String

def events (x : Exchange) : List Event := writes x.infos ++ [.wrote (.final x.fields)]
def sections (x : Exchange) : List (Request × Section) :=
  expected x.owner x.infos ++ [(x.owner, .final x.fields)]

-- A successful final advances exactly once, with a fresh field section.
-- The next request can have another method and gets a fresh allowance.
theorem pipeline (cap : Nat) (xs : List Exchange) (later : List Request)
    (ok : ∀ x ∈ xs, x.infos.length ≤ cap) :
    run cap cap (xs.map Exchange.owner ++ later) (xs.flatMap events) =
      ⟨xs.flatMap sections, later, cap, .ready⟩ := by
  induction xs with
  | nil => simp [run]
  | cons x xs ih =>
    have enough := ok x (by simp)
    have next := ih (by intro y hy; exact ok y (by simp [hy]))
    simp only [List.map_cons, List.cons_append, List.flatMap_cons, events, List.append_assoc]
    rw [interval _ _ _ _ _ _ enough]
    simp only [List.cons_append, List.nil_append, run]
    rw [next]
    simp [prepend, sections]

-- Counting final responses alone accepts an implementation that silently
-- drops a requested hint. RFC 8297 permits choosing whether to offer hints.
-- Honoring an accepted application write is a separate library obligation.
theorem omission :
    let q : Request := ⟨1, "HEAD"⟩
    let good := run 1 1 [q] [.wrote (.interim (.hint ["</a>"])), .wrote (.final [])]
    let skipped := run 1 1 [q] [.wrote (.final [])]
    good.pending = skipped.pending ∧ good.stop = skipped.stop ∧ good.sent ≠ skipped.sent := by
  decide

#print axioms interval
#print axioms excess
#print axioms allowance
#print axioms partialStops
#print axioms pipeline
#print axioms omission

end EarlyHints
