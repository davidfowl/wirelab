import Writes
namespace Pump
open Chunks

-- Model of a bounded relay. Writes records the observable trace, not a
-- requirement for implementations to retain blocks after forwarding.
def relay (left : Nat) : List Bytes → List Bytes
  | [] => []
  | x :: xs => x.take left :: relay (left - x.length) xs

def residue (left : Nat) : List Bytes → Bytes
  | [] => []
  | x :: xs => x.drop left ++ residue (left - x.length) xs

theorem sends (left : Nat) (xs : List Bytes) :
    (relay left xs).flatten = xs.flatten.take left := by
  induction xs generalizing left with
  | nil => simp [relay]
  | cons x xs ih => simp [relay,ih,List.take_append_eq_append_take]

theorem retains (left : Nat) (xs : List Bytes) :
    residue left xs = xs.flatten.drop left := by
  induction xs generalizing left with
  | nil => simp [residue]
  | cons x xs ih => simp [residue,ih,List.drop_append_eq_append_drop]

theorem split (left : Nat) (a b : List Bytes) :
    relay left (a ++ b) = relay left a ++ relay (left - a.flatten.length) b := by
  induction a generalizing left with
  | nil => simp [relay]
  | cons x xs ih => simp [relay,ih,Nat.sub_sub]

theorem bounded (left cap : Nat) (xs : List Bytes)
    (input : ∀ x ∈ xs, x.length ≤ cap) :
    ∀ y ∈ relay left xs, y.length ≤ cap := by
  induction xs generalizing left with
  | nil => simp [relay]
  | cons x xs ih =>
    simp only [List.forall_mem_cons] at input
    rw [relay,List.forall_mem_cons]
    exact ⟨by rw [List.length_take]; exact Nat.le_trans (Nat.min_le_right _ _) input.1,
      ih _ input.2⟩

-- Completion is an explicit input from the framing layer. A zero chunk
-- is emitted only after enough input AND successful trailer validation.
def wire (left : Nat) (reads : List Bytes) (clean : Bool) (next : Bytes) :=
  let trace := Writes.chunks (relay left reads)
  if clean && left ≤ reads.flatten.length then encode trace next
  else Writes.interrupted trace

theorem exactRelay (reads : List Bytes) (payload suffix next : Bytes)
    (source : reads.flatten = payload ++ suffix) :
    residue payload.length reads = suffix ∧
    decode ((Writes.chunks (relay payload.length reads)).length + 1)
      (wire payload.length reads true next) = some (payload,next) := by
  constructor
  · simp [retains,source]
  · have enough : payload.length ≤ reads.flatten.length := by simp [source]
    simp only [wire,enough,decide_true,Bool.and_self,if_true]
    rw [Writes.streamRoundTrip,sends,source]
    simp

theorem premature (left fuel : Nat) (reads : List Bytes) (clean : Bool) (next : Bytes)
    (bad : clean = false ∨ reads.flatten.length < left) :
    decode fuel (wire left reads clean next) = none := by
  rcases bad with h | h
  · simp [wire,h,Writes.interruption]
  · have no : ¬ (clean && left ≤ reads.flatten.length) := by simp only [Bool.and_eq_true,decide_eq_true_eq]; omega
    unfold wire
    rw [if_neg no,Writes.interruption]

end Pump
#print axioms Pump.exactRelay
#print axioms Pump.premature
#print axioms Pump.split

namespace Download
open Chunks

-- Inputs come from the framing decoder. "eof" means orderly transport EOF.
inductive Mode where
  | fixed (size : Nat)
  | chunked
  | close

inductive EndEvent where
  | pending
  | eof
  | trailerEnd
  | fault
deriving DecidableEq

-- Independent acceptance relation over delivered payload and terminal evidence.
inductive Complete : Mode → Bytes → EndEvent → Prop where
  | counted (xs : Bytes) : Complete (.fixed xs.length) xs .pending
  | countedEof (xs : Bytes) : Complete (.fixed xs.length) xs .eof
  | terminated (xs : Bytes) : Complete .chunked xs .trailerEnd
  | closed (xs : Bytes) : Complete .close xs .eof

def commit (m : Mode) (seen : Nat) (ev : EndEvent) : Bool :=
  match m with
  | .fixed n => seen == n && (ev == .pending || ev == .eof)
  | .chunked => ev == .trailerEnd
  | .close => ev == .eof

theorem correct (m : Mode) (xs : Bytes) (ev : EndEvent) :
    commit m xs.length ev = true ↔ Complete m xs ev := by
  constructor
  · cases m <;> cases ev <;> simp [commit] <;> intros <;> subst_vars <;> constructor
  · intro h
    cases h <;> simp [commit]

theorem segmentation (m : Mode) (a b : List Bytes) (ev : EndEvent)
    (same : a.flatten = b.flatten) :
    commit m a.flatten.length ev = true ↔ Complete m b.flatten ev := by
  rw [same,correct]

theorem samePayloadDifferentResult (xs : Bytes) :
    commit .chunked xs.length .trailerEnd = true ∧
    commit .chunked xs.length .eof = false ∧
    commit .close xs.length .eof = true := by simp [commit]

end Download
#print axioms Download.correct
#print axioms Download.segmentation
