import Std

namespace PipelineEffects

-- Fixture contract. No concurrent writers, failures, transformations or cache.
abbrev Bytes := List UInt8
abbrev Key := List UInt8
abbrev Store := Key → Option Bytes
abbrev Reply := Nat × Bytes

inductive Request where
  | put (key : Key) (value : Bytes)
  | get (key : Key)

def readReply : Option Bytes → Reply
  | none => (404, [])
  | some value => (200, value)

-- A serial handler updates the store as each operation completes.
def step (s : Store) : Request → Store × Reply
  | .put key value =>
    ((fun k => if k = key then some value else s k), (if (s key).isSome then 204 else 201, []))
  | .get key => (s, readReply (s key))

def execute (s : Store) : List Request → Store × List Reply
  | [] => (s, [])
  | r :: rs =>
    let (s', reply) := step s r
    let (last, replies) := execute s' rs
    (last, reply :: replies)

-- Independent oracle. Search backward through requests before the GET.
-- Ignore reads and writes to every other key.
def latest (key : Key) : List Request → Option Bytes
  | [] => none
  | .get _ :: rs => latest key rs
  | .put k v :: rs => if key = k then some v else latest key rs

theorem compose (s : Store) (xs ys : List Request) :
    execute s (xs ++ ys) =
      ((execute (execute s xs).1 ys).1,
       (execute s xs).2 ++ (execute (execute s xs).1 ys).2) := by
  induction xs generalizing s with
  | nil => simp [execute]
  | cons x xs ih => simp [execute, ih]

theorem replyCount (s : Store) (xs : List Request) :
    (execute s xs).2.length = xs.length := by
  induction xs generalizing s with
  | nil => rfl
  | cons x xs ih => simp [execute, ih]

theorem stateAfter (s : Store) (xs : List Request) (key : Key) :
    (execute s xs).1 key = (latest key xs.reverse).or (s key) := by
  rw [← List.reverse_reverse xs]
  simp only [List.reverse_reverse (List.reverse xs)]
  generalize xs.reverse = rs
  induction rs with
  | nil => rfl
  | cons r rs ih =>
    rw [List.reverse_cons]
    cases r with
    | get _ => simp [compose, execute, step, latest, ih]
    | put k v =>
      by_cases eq : key = k
      · subst k
        simp [compose, execute, step, latest]
      · simp [compose, execute, step, latest, eq, ih]

-- The suffix may already be in the input buffer. The indexed reply
-- still has to match the most recent preceding write to this target.
theorem getAt (s : Store) (before after : List Request) (key : Key) :
    (execute s (before ++ .get key :: after)).2[before.length]? =
      some (readReply ((latest key before.reverse).or (s key))) := by
  rw [compose]
  simp [List.getElem?_append_right, replyCount, execute, step, stateAfter]

-- A status and byte count alone cannot distinguish a stale response.
theorem sameShape (old new : Bytes) (size : old.length = new.length) (different : old ≠ new) :
    let stale := readReply (some old)
    let fresh := readReply (some new)
    stale.1 = fresh.1 ∧ stale.2.length = fresh.2.length ∧ stale ≠ fresh := by
  simp [readReply, size, different]

#print axioms getAt
#print axioms sameShape
end PipelineEffects
