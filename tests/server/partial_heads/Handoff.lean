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

-- Blood std/bytes.blood, Bytes.reserve and next_grow_cap. For a nonempty
-- buffer this is the first candidate, before any repeated doubling. Above
-- half the u64 range the library requests exactly want. Assume n + ask
-- fits u64, allocation succeeds, and cap denotes usable bytes.
def candidate (cap want : Nat) :=
  if want ≤ cap then cap else if cap > 9223372036854775807 then want else 2 * cap

-- The first candidate suffices. Spare space prevents growth, and a full
-- block needs at most one doubling, even if the receive then WouldBlock.
theorem oneStep (n cap block : Nat) (nonempty : 0 < n) (fits : n ≤ cap) (positive : 0 < block) :
    let want := n + request n cap block
    let next := candidate cap want
    want ≤ next ∧ (n < cap → next = cap) ∧ (n = cap → cap < next ∧ next ≤ 2 * cap) := by
  have h := progress n cap block fits positive
  have full : n = cap → request n cap block ≤ cap := by
    intro eq
    simp [request, eq]
    split <;> omega
  dsimp only [candidate]
  split <;> try split
  all_goals omega

-- Conditional model: the new visible capacity must equal candidate at
-- EVERY step. Bytes.grow's argument alone does not establish this.
-- The first handoff may compact a short prefix inherited from an earlier
-- request. Then only append to this same unfinished head. Zero new bytes
-- models WouldBlock after reservation, not a successful read of zero bytes.
inductive ExactGrowth (block : Nat) : Nat → Nat → Prop where
  | start {n cap} : 0 < n → n ≤ cap → 64 ≤ cap → ExactGrowth block n (kept n cap)
  | receive {n cap got} : ExactGrowth block n cap → got ≤ request n cap block →
      ExactGrowth block (n + got) (candidate cap (n + request n cap block))

theorem boundedReceive {n cap block got : Nat}
    (nonempty : 0 < n) (fits : n ≤ cap) (floor : 64 ≤ cap)
    (bounded : cap ≤ max 64 (2*n)) (positive : 0 < block) (received : got ≤ request n cap block) :
    let next := candidate cap (n + request n cap block)
    n + got ≤ next ∧ 64 ≤ next ∧ next ≤ max 64 (2*(n + got)) := by
  have step := oneStep n cap block nonempty fits positive
  dsimp only at step ⊢
  omega

-- Every finite prefix of attempts still takes the transfer branch.
-- The argument starts over if parsing consumes bytes for a previous head.
theorem noSecondCopyExactGrowth {n cap block : Nat} (positive : 0 < block) (r : ExactGrowth block n cap) :
    0 < n ∧ n ≤ cap ∧ 64 ≤ cap ∧ (cap ≤ 64 ∨ cap ≤ 2*n) := by
  induction r with
  | start nonempty fits floor =>
    unfold kept
    split <;> omega
  | receive _ received ih =>
    obtain ⟨nonempty, fits, floor, bounded⟩ := ih
    have step := boundedReceive nonempty fits floor (by omega) positive received
    dsimp only at step
    omega

-- Model the byte-buffer path in compiler/llvm/buf/resize.blood. Within
-- the existing backing class the target fits. Otherwise the grow uses
-- at least twice the backing capacity. Assume the new visible length is
-- that requested size. This is not a proof of the compiler or allocator.
def visible (backing target : Nat) :=
  if target ≤ backing then target else max target (2 * backing)

-- The cached class for 65 bytes is 96 (std/rt/buf.blood). The first
-- park copies, then even one byte of progress can trigger another copy.
theorem class96SecondCopy :
    let first := kept 65 8192
    let ask := request 65 first 8192
    let target := candidate first (65 + ask)
    let actual := visible 96 target
    first = 65 ∧ 1 ≤ ask ∧ target = 130 ∧ actual = 192 ∧
    2 * (65 + 1) < actual ∧ kept (65 + 1) actual = 66 := by decide

-- Pass this explicit capacity to Bytes.with_capacity before copying.
def rounded (n : Nat) := 2 ^ ((max 64 n - 1).log2 + 1)

theorem smallest (n k : Nat) (fits : max 64 n ≤ 2^k) : rounded n ≤ 2^k :=
  Nat.pow_le_pow_right (by decide)
    ((Nat.log2_lt (n := max 64 n - 1) (by omega)).mpr (by omega))

theorem roundedBound (n : Nat) : max 64 n ≤ rounded n ∧ rounded n ≤ max 64 (2*n) := by
  have upper := Nat.lt_log2_self (n := max 64 n - 1)
  have lower := Nat.log2_self_le (n := max 64 n - 1) (by omega)
  by_cases short : n ≤ 64
  · have h := smallest n 6 (by omega)
    unfold rounded at *
    omega
  · unfold rounded
    rw [Nat.pow_succ] at upper ⊢
    omega

-- Successful attempts within Blood's live capacity limit (2^48).
-- 'backing' is a model parameter, not an assertion about the runtime.
inductive RoundedAttempts (backing : Nat → Nat) (block : Nat) : Nat → Nat → Prop where
  | start {n} : 0 < n → RoundedAttempts backing block n (rounded n)
  | receive {n cap got} : RoundedAttempts backing block n cap → cap < 2^48 →
      got ≤ request n cap block → RoundedAttempts backing block (n + got)
        (visible (backing cap) (candidate cap (n + request n cap block)))

-- Only starts from an explicitly rounded compaction, not an arbitrary
-- inherited buffer. If powers of two have exact backing, every attempt
-- preserves alignment, so the conditional theorem applies at every park.
theorem noSecondCopyRounded {backing : Nat → Nat} {n cap block : Nat}
    (aligned : ∀ k : Nat, 64 ≤ 2^k → 2^k < 2^48 → backing (2^k) = 2^k)
    (positive : 0 < block) (r : RoundedAttempts backing block n cap) :
    (∃ k : Nat, cap = 2^k) ∧ (cap ≤ 64 ∨ cap ≤ 2*n) := by
  suffices (∃ k : Nat, cap = 2^k) ∧ ExactGrowth block n cap from
    ⟨this.1, (noSecondCopyExactGrowth positive this.2).2.2.2⟩
  induction r with
  | @start n nonempty =>
    have h := roundedBound n
    have eq : kept n (rounded n) = rounded n := if_pos (by omega)
    exact ⟨⟨_, rfl⟩, eq ▸ ExactGrowth.start nonempty (cap := rounded n) (by omega) (by omega)⟩
  | @receive n cap got _ live received ih =>
    obtain ⟨⟨k, rfl⟩, prev⟩ := ih
    have floor := (noSecondCopyExactGrowth positive prev).2.2.1
    rw [aligned k floor live]
    have step (want : Nat) : visible (2^k) (candidate (2^k) want) = candidate (2^k) want ∧
        ∃ j : Nat, candidate (2^k) want = 2^j := by
      unfold candidate
      split
      · exact ⟨if_pos (by omega), k, rfl⟩
      · rw [if_neg (by omega)]
        exact ⟨by simp [visible], k + 1, by rw [Nat.pow_succ, Nat.mul_comm]⟩
    rw [(step _).1]
    exact ⟨(step _).2, .receive prev received⟩

end HeadHandoff
