import Writes

namespace ChunkStream
open Chunks
-- The input alphabet is bytes. No preclassified chunk or delimiter events.
-- Fuel counts allowed size lines including the last one, as in Chunks.decode.
-- rev records the payload trace in reverse, independent of buffering policy.
inductive State where
  | size (fuel : Nat) (acc : Option Nat) (rev : Bytes)
  | sizeLF (fuel n : Nat) (rev : Bytes)
  | data (fuel left : Nat) (rev : Bytes)
  | dataLF (fuel : Nat) (rev : Bytes)
  | lastCR (rev : Bytes)
  | lastLF (rev : Bytes)
  | done (rev rest : Bytes)
  | bad
  deriving Repr, DecidableEq

def start : Nat → Bytes → State
  | 0, _ => .bad
  | f+1, rev => .size f none rev

def step : State → UInt8 → State
  | .size f acc rev, b =>
    if b == 13 then match acc with
      | none => .bad
      | some n => .sizeLF f n rev
    else match unhex b with
      | none => .bad
      | some d => .size f (some (acc.getD 0 * 16 + d)) rev
  | .sizeLF f n rev, b =>
    if b != 10 then .bad else if n == 0 then .lastCR rev else .data f n rev
  | .data f (k+1) rev, b => .data f k (b :: rev)
  | .data f 0 rev, b => if b == 13 then .dataLF f rev else .bad
  | .dataLF f rev, b => if b == 10 then start f rev else .bad
  | .lastCR rev, b => if b == 13 then .lastLF rev else .bad
  | .lastLF rev, b => if b == 10 then .done rev [] else .bad
  | .done rev rest, b => .done rev (b :: rest)
  | .bad, _ => .bad

def feed (q : State) (xs : Bytes) := xs.foldl step q
def finish : State → Option (Bytes × Bytes)
  | .done rev rest => some (rev.reverse,rest.reverse)
  | _ => none
def eval (q : State) (xs : Bytes) := finish (feed q xs)

theorem split (q : State) (blocks : List Bytes) :
    blocks.foldl feed q = feed q blocks.flatten := by
  induction blocks generalizing q with
  | nil => rfl
  | cons x xs ih => rw [List.foldl_cons,ih,List.flatten_cons]; exact List.foldl_append.symm

@[simp] theorem cons (q : State) (b : UInt8) (xs : Bytes) :
    eval q (b :: xs) = eval (step q b) xs := rfl

@[simp] theorem failed (xs : Bytes) : eval .bad xs = none := by
  induction xs with
  | nil => rfl
  | cons b xs ih => exact ih

theorem stopped (rev rest xs : Bytes) :
    eval (.done rev rest) xs = some (rev.reverse,rest.reverse ++ xs) := by
  induction xs generalizing rest with
  | nil => simp [eval,feed,finish]
  | cons b xs ih => rw [cons,step,ih]; simp

def afterSize (f n : Nat) (rev : Bytes) : State :=
  if n == 0 then .lastCR rev else .data f n rev

theorem size (f : Nat) (acc : Option Nat) (rev xs : Bytes) :
    eval (.size f acc rev) xs =
    (readSize xs acc).bind (fun p => eval (afterSize f p.1 rev) p.2) := by
  induction xs generalizing acc with
  | nil => rfl
  | cons b xs ih =>
    by_cases h : b = 13
    · subst b
      cases acc with
      | none => simp [step,readSize]
      | some n =>
        cases xs with
        | nil => rfl
        | cons c cs =>
          by_cases hc : c = 10
          · subst c; simp [step,readSize,afterSize]
          · simp [step,readSize,hc]
    · cases hd : unhex b <;> simp [step,readSize,h,hd,ih,Nat.mul_comm]

theorem last (rev xs : Bytes) : eval (.lastCR rev) xs =
    match xs with
    | 13 :: 10 :: rest => some (rev.reverse,rest)
    | _ => none := by
  cases xs with
  | nil => rfl
  | cons b xs =>
    by_cases h : b = 13
    · subst b
      cases xs with
      | nil => rfl
      | cons c cs =>
        by_cases hc : c = 10
        · subst c; simp [step,stopped]
        · simp [step,hc]
    · simp [step,h]

theorem data (f n : Nat) (rev xs : Bytes) :
    eval (.data f n rev) xs =
    match xs.drop n with
    | 13 :: 10 :: rest => eval (start f ((xs.take n).reverse ++ rev)) rest
    | _ => none := by
  induction n generalizing rev xs with
  | zero =>
    cases xs with
    | nil => rfl
    | cons b xs =>
      by_cases h : b = 13
      · subst b
        cases xs with
        | nil => rfl
        | cons c cs =>
          by_cases hc : c = 10
          · subst c; simp [step]
          · simp [step,hc]
      · simp [step,h]
  | succ k ih =>
    cases xs with
    | nil => rfl
    | cons b xs => simp [step,ih]

theorem exactDecode (fuel : Nat) (rev xs : Bytes) :
    eval (start fuel rev) xs =
    (decode fuel xs).map (fun p => (rev.reverse ++ p.1,p.2)) := by
  induction fuel generalizing rev xs with
  | zero => simp [start,decode]
  | succ f ih =>
    rw [start,size,decode]
    cases hs : readSize xs none with
    | none => rfl
    | some p =>
      obtain ⟨n,rest⟩ := p
      cases n with
      | zero =>
        simp [afterSize,last]
        cases rest with
        | nil => rfl
        | cons b bs =>
          cases bs with
          | nil => by_cases h : b = 13 <;> simp [h]
          | cons c cs =>
            by_cases h : b = 13 <;> by_cases g : c = 10 <;> simp [h,g]
      | succ n =>
        simp [afterSize,data]
        cases hd : rest.drop (n+1) with
        | nil => rfl
        | cons b bs =>
          cases bs with
          | nil => by_cases h : b = 13 <;> simp [h]
          | cons c cs =>
            by_cases h : b = 13 <;> by_cases g : c = 10 <;> simp [h,g,ih]
            cases decode f cs <;> simp

theorem segmented (fuel : Nat) (blocks : List Bytes) :
    finish (blocks.foldl feed (start fuel [])) = decode fuel blocks.flatten := by
  rw [split]
  change eval _ _ = _
  rw [exactDecode]
  cases decode fuel blocks.flatten <;> simp

theorem roundTrip (writes reads : List Bytes) (suffix : Bytes)
    (wire : reads.flatten = encode (Writes.chunks writes) suffix) :
    finish (reads.foldl feed (start ((Writes.chunks writes).length+1) [])) =
      some (writes.flatten,suffix) := by
  rw [segmented,wire,Writes.streamRoundTrip]

theorem incomplete (fuel : Nat) (cs : List Chunk) (reads : List Bytes)
    (wire : reads.flatten = Writes.interrupted cs) :
    finish (reads.foldl feed (start fuel [])) = none := by
  rw [segmented,wire,Writes.interruption]

#print axioms exactDecode
#print axioms segmented
#print axioms roundTrip
#print axioms incomplete
end ChunkStream

namespace ChunkStream
open Chunks

-- Once completion was observable, no continuation can revise payload
-- or take bytes back from the suffix.
theorem irrevocable (q : State) (out tail more : Bytes)
    (h : finish q = some (out,tail)) :
    finish (feed q more) = some (out,tail ++ more) := by
  cases q <;> simp [finish] at h
  obtain ⟨rfl,rfl⟩ := h
  exact stopped _ _ _

-- Any wire accepted exactly at its end excludes every shorter prefix.
-- This also covers noncanonical input like upper-case sizes and leading zeros.
theorem properPrefix (fuel : Nat) (reads : List Bytes) (missing payload : Bytes)
    (h : decode fuel (reads.flatten ++ missing) = some (payload,[]))
    (short : missing ≠ []) :
    finish (reads.foldl feed (start fuel [])) = none := by
  cases ha : finish (reads.foldl feed (start fuel [])) with
  | none => rfl
  | some p =>
    obtain ⟨out,tail⟩ := p
    have longer := irrevocable _ _ _ missing ha
    have eq := segmented fuel (reads ++ [missing])
    rw [List.foldl_append, List.foldl_cons, List.foldl_nil,
        List.flatten_append, List.flatten_cons, List.flatten_nil, List.append_nil,
        h, longer] at eq
    simp [short] at eq

#print axioms irrevocable
#print axioms properPrefix
end ChunkStream
