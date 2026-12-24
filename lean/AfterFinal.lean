import FixedDrain

namespace AfterFinal
open FixedDrain

-- Persistent branch after a complete empty response. Ignore the queue
-- and parse events while moving the remaining bytes in FIFO order.
structure Counts where
  sent : Nat
  relayed : Nat
  taken : Nat
  deriving DecidableEq, Repr

def Ordered (size window : Nat) (p : Counts) : Prop :=
  p.taken ≤ p.relayed ∧ p.relayed ≤ p.sent ∧ p.sent ≤ size ∧
  p.sent - p.relayed ≤ window ∧ p.relayed - p.taken ≤ window

inductive Move (size window : Nat) : Counts → Counts → Prop where
  | send (s f r : Nat) : s < size → s-f < window →
      Move size window ⟨s,f,r⟩ ⟨s+1,f,r⟩
  | relay (s f r : Nat) : f < s → f-r < window →
      Move size window ⟨s,f,r⟩ ⟨s,f+1,r⟩
  | drain (s f r : Nat) : r < f →
      Move size window ⟨s,f,r⟩ ⟨s,f,r+1⟩

-- Enumerate all byte moves, independently of the control-only events.
def moves (n w : Nat) (p : Counts) : List Counts :=
  let s := p.sent
  let f := p.relayed
  let r := p.taken
  (if s < n ∧ s-f < w then [⟨s+1,f,r⟩] else []) ++
  (if f < s ∧ f-r < w then [⟨s,f+1,r⟩] else []) ++
  (if r < f then [⟨s,f,r+1⟩] else [])

theorem enumerates : q ∈ moves n w p ↔ Move n w p q := by
  constructor
  · rcases p with ⟨s,f,r⟩
    simp only [moves,List.mem_append]
    rintro ((h|h)|h)
    · split at h
      · rename_i a
        rw [List.mem_singleton.mp h]
        exact .send _ _ _ a.1 a.2
      · contradiction
    · split at h
      · rename_i a
        rw [List.mem_singleton.mp h]
        exact .relay _ _ _ a.1 a.2
      · contradiction
    · split at h
      · rename_i a
        rw [List.mem_singleton.mp h]
        exact .drain _ _ _ a
      · contradiction
  · intro step
    cases step <;> simp_all [moves]

#print axioms enumerates

def remaining (n : Nat) (p : Counts) :=
  (n-p.sent) + (n-p.relayed) + (n-p.taken)

theorem advance (h : Ordered n w p) (step : Move n w p q) :
    Ordered n w q ∧ remaining n p = remaining n q + 1 := by
  cases step <;> simp only [Ordered,remaining] at * <;> omega

theorem enabled (positive : 0 < w) (h : Ordered n w p) (pending : p.taken < n) :
    ∃ q, Move n w p q := by
  rcases p with ⟨s,f,r⟩
  simp only [Ordered] at h
  change r < n at pending
  by_cases a : r < f
  · exact ⟨_,.drain s f r a⟩
  by_cases b : f < s
  · exact ⟨_,.relay s f r b (by omega)⟩
  exact ⟨_,.send s f r (by omega) (by omega)⟩

-- A sequence of actual byte moves. Stuttering requires a fairness assumption.
inductive Path (n w : Nat) : Counts → Counts → Nat → Prop where
  | nil (p) : Path n w p p 0
  | more : Move n w p q → Path n w q t k → Path n w p t (k+1)

theorem rank (h : Ordered n w p) (path : Path n w p q k) :
    Ordered n w q ∧ remaining n p = remaining n q + k := by
  induction path with
  | nil => exact ⟨h,rfl⟩
  | more step _ ih =>
    obtain ⟨valid,eq⟩ := advance h step
    obtain ⟨last,decrease⟩ := ih valid
    exact ⟨last,by omega⟩

theorem maximal (positive : 0 < w) (path : Path n w ⟨0,0,0⟩ p k)
    (done : ¬ ∃ q, Move n w p q) :
    p = ⟨n,n,n⟩ ∧ k = 3*n := by
  have init : Ordered n w ⟨0,0,0⟩ := by simp [Ordered]
  obtain ⟨ord,eq⟩ := rank init path
  have stop : ¬ p.taken < n := fun h => done (enabled positive ord h)
  rcases p with ⟨s,f,r⟩
  simp only [Ordered,remaining] at *
  have hs : s = n := by omega
  have hf : f = n := by omega
  have hr : r = n := by omega
  exact ⟨by rw [hs,hf,hr],by omega⟩

theorem bounded (path : Path n w ⟨0,0,0⟩ p k) : k ≤ 3*n := by
  have eq := (rank (by simp [Ordered]) path).2
  simp only [remaining] at eq
  omega

-- The sender may queue a successor while the receiver is still draining.
-- The hypothesis is the FIFO byte stream, including bytes already consumed.
theorem successor (body used next : Bytes) (packets : List Bytes)
    (ord : Ordered body.length w p) (queued : p.sent = body.length)
    (consumed : used.length = p.taken)
    (fifo : used ++ packets.flatten = body ++ next) :
    drain (p.sent - p.taken) packets = some next := by
  have len := congrArg List.length fifo
  simp only [List.length_append] at len
  unfold Ordered at ord
  rw [queued,exact,if_pos (by omega)]
  have eq := congrArg (List.drop body.length) fifo
  rw [List.drop_append_eq_append_drop,
      List.drop_eq_nil_of_le (show used.length ≤ body.length by omega),
      List.nil_append,consumed] at eq
  simpa using eq

#print axioms advance
#print axioms enabled
#print axioms maximal
#print axioms bounded
#print axioms successor
end AfterFinal
