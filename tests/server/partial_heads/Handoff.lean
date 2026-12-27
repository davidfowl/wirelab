import Std

namespace HeadHandoff

-- One connection. A cut is a suspension of an incomplete head, not a
-- packet. Multiple reads may precede it. The caller supplies any credit
-- for worker delay (room.blood call, shutdown.blood visit_guest).
structure Cut where
  chunk : List UInt8
  capacity : Nat
  credit : Nat

structure State where
  saved : List UInt8
  deadline : Nat
  copied : Nat

-- Logical bytes copied at parking only. Excludes receive, buffer growth,
-- parsing, allocator effects and the later copy of a completed head.
def copyInto (dst : List UInt8) : List UInt8 → List UInt8 × Nat
  | [] => (dst, 0)
  | b :: rest =>
    let (out, n) := copyInto (dst ++ [b]) rest
    (out, n + 1)

theorem copySpec (dst bytes : List UInt8) :
    copyInto dst bytes = (dst ++ bytes, bytes.length) := by
  induction bytes generalizing dst with
  | nil => simp [copyInto]
  | cons b rest ih => simp [copyInto, ih]

-- Decide whether to move from the current length and backing capacity.
-- serve_exchanges takes visit.head and replaces it with an empty buffer.
-- At the next await_head suspension, the worker relinquishes rx and the
-- next worker resumes with the parked bytes as its only input so far.
abbrev Move := Nat → Nat → Bool

def park (move : Move) (s : State) (cut : Cut) : State :=
  let rx := s.saved ++ cut.chunk
  let (saved, copied) := if move rx.length cut.capacity then (rx, 0) else copyInto [] rx
  ⟨saved, s.deadline + cut.credit, s.copied + copied⟩

def run (move : Move) (s : State) : List Cut → State
  | [] => s
  | c :: cs => run move (park move s c) cs

theorem preserved (move : Move) (s : State) (cuts : List Cut) :
    (run move s cuts).saved = s.saved ++ (cuts.map Cut.chunk).flatten ∧
    (run move s cuts).deadline = s.deadline + (cuts.map Cut.credit).sum := by
  induction cuts generalizing s with
  | nil => simp [run]
  | cons c cs ih =>
    have step := ih (park move s c)
    simp only [run, step.1, step.2]
    simp [park, copySpec, Nat.add_assoc]
    split <;> simp

-- Independent of the policy, including a threshold on capacity. The
-- parser's boundary is supplied, not inferred. The last read can also
-- contain a pipelined successor (RFC 9112 §9.3.2).
theorem pipeline (move : Move) (origin : Nat) (cuts : List Cut)
    (last head suffix : List UInt8)
    (segmentation : (cuts.map Cut.chunk).flatten ++ last = head) :
    let s := run move ⟨[], origin, 0⟩ cuts
    let input := s.saved ++ (last ++ suffix)
    input.take head.length = head ∧ input.drop head.length = suffix ∧
    s.deadline = origin + (cuts.map Cut.credit).sum := by
  have h := preserved move ⟨[], origin, 0⟩ cuts
  simp [h.1, h.2, ← List.append_assoc, segmentation]

theorem moving (s : State) (cuts : List Cut) :
    (run (fun _ _ => true) s cuts).copied = s.copied := by
  induction cuts generalizing s with
  | nil => rfl
  | cons c cs ih => simp [run, ih, park]

-- One new byte at each suspension copies prefixes of length 1 through n.
-- The final non-suspending read is not one of the n cuts.
theorem unitCopies (cuts : List Cut) (one : ∀ c ∈ cuts, c.chunk.length = 1) (origin : Nat) :
    2 * (run (fun _ _ => false) ⟨[], origin, 0⟩ cuts).copied =
      cuts.length * (cuts.length + 1) := by
  suffices ∀ s, 2 * (run (fun _ _ => false) s cuts).copied =
      2 * s.copied + 2 * cuts.length * s.saved.length + cuts.length * (cuts.length + 1) by
    simpa using this ⟨[], origin, 0⟩
  induction cuts with
  | nil => simp [run]
  | cons c cs ih =>
    intro s
    have first := one c (by simp)
    specialize ih (fun d hd => one d (by simp [hd])) (park (fun _ _ => false) s c)
    rw [run, ih]
    simp [park, copySpec, first, Nat.mul_succ, Nat.succ_mul, Nat.mul_add, Nat.add_mul]
    omega

-- Assumes exclusive transfer, successful storage and resumption, a fixed
-- nonzero deadline, and clock arithmetic without overflow. Credit is an
-- input, so this does not predict how a change affects scheduling. No
-- compiler, memory reclamation or timing claim follows from these proofs.

end HeadHandoff

namespace HeadHandoff

-- Blood 0.0.19 starts a fresh bulk push at max 64 n. An existing buffer
-- instead keeps its capacity on transfer. The bound applies while parked,
-- not during a receive or inside the allocator.
def kept (n cap : Nat) := if cap ≤ 64 ∨ cap ≤ 2*n then cap else max 64 n

theorem capacity (n cap : Nat) (fits : n ≤ cap) :
    n ≤ kept n cap ∧ kept n cap ≤ max 64 (2*n) := by
  unfold kept
  split <;> omega

-- A nonzero receive size matters because zero from recv denotes EOF.
def request (n cap block : Nat) :=
  let room := if cap - n = 0 then cap else cap - n
  if n ≠ 0 ∧ room < block then room else block

theorem progress (n cap block : Nat) (fits : n ≤ cap) (positive : 0 < block) :
    0 < request n cap block ∧ request n cap block ≤ block ∧
    (0 < n → n < cap → n + request n cap block ≤ cap) := by
  unfold request
  dsimp
  split <;> split <;> omega

end HeadHandoff
