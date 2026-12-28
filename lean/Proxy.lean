-- What a proxy may do with the parsed parts of a message.
-- Names are already compared without case. Reading the bytes is proved elsewhere.
namespace Proxy

structure Field where
  name : Nat
  value : Nat
deriving DecidableEq, Repr

-- `named` is what the received Connection field lists. `hop` are the fields that
-- never leave a connection. `own` are the names only the proxy may write, such
-- as Host, Content-Length, Forwarded and X-Forwarded-For.
def keep (hop own named : List Nat) (f : Field) : Bool :=
  !(hop.contains f.name || own.contains f.name || named.contains f.name)

def forward (hop own named : List Nat) (added received : List Field) : List Field :=
  received.filter (keep hop own named) ++ added

-- A field for one connection stays on it, unless the proxy wrote its own.
theorem stays (hop own named : List Nat) (added received : List Field) (f : Field)
    (sent : f ∈ forward hop own named added received)
    (local_ : f.name ∈ hop ∨ f.name ∈ named) : f ∈ added := by
  simp only [forward,List.mem_append,List.mem_filter,keep] at sent
  rcases sent with ⟨_,k⟩ | h
  · rcases local_ with h | h <;> simp_all
  · exact h

-- Whatever the client sent or named, the origin sees the proxy's own fields:
-- all of them, and under those names nothing else.
theorem ours (hop own named : List Nat) (added received : List Field) :
    (forward hop own named added received).filter (fun f => own.contains f.name) =
      added.filter (fun f => own.contains f.name) := by
  simp only [forward,List.filter_append,List.filter_filter]
  have : received.filter (fun f => own.contains f.name && keep hop own named f) = [] := by
    apply List.filter_eq_nil_iff.mpr
    intro f _
    cases h : own.contains f.name <;> simp only [keep,h] <;> simp
  rw [this,List.nil_append]

theorem written (hop own named : List Nat) (added received : List Field) (f : Field)
    (h : f ∈ added) : f ∈ forward hop own named added received := by
  simp [forward,h]

-- Every other field arrives with its values, repeats and order as received.
theorem order (hop own named : List Nat) (added received : List Field) (n : Nat)
    (h : n ∉ hop) (o : n ∉ own) (c : n ∉ named) (a : ∀ f ∈ added, f.name ≠ n) :
    (forward hop own named added received).filter (fun f => f.name == n) =
      received.filter (fun f => f.name == n) := by
  have none : added.filter (fun f => f.name == n) = [] := by
    apply List.filter_eq_nil_iff.mpr
    intro f m
    simpa using a f m
  simp only [forward,List.filter_append,List.filter_filter,none,List.append_nil]
  apply List.filter_congr
  intro f _
  by_cases e : f.name = n
  · subst e; simp [keep,h,o,c]
  · simp [e]

-- The published mistake: write first, then remove what the client named.
def writeFirst (hop named : List Nat) (added received : List Field) : List Field :=
  (received ++ added).filter (fun f => !(hop.contains f.name || named.contains f.name))

theorem erased : ∃ (named : List Nat) (f : Field),
    f ∉ writeFirst [] named [f] [] ∧ f ∈ forward [] [f.name] named [f] [] :=
  ⟨[7],⟨7,1⟩,by decide,by decide⟩

-- Max-Forwards on TRACE and OPTIONS. none: answer here. some n: send with n.
def next (cap received : Nat) : Option Nat :=
  if received = 0 then none else some (min (received - 1) cap)

theorem zero (cap : Nat) : next cap 0 = none := rfl

theorem lesser (cap n : Nat) : next cap (n + 1) = some (min n cap) := by simp [next]

-- How many of these proxies pass a request on, in a chain or a loop.
def passes : List Nat → Nat → Nat
  | [],_ => 0
  | cap :: rest,n => match next cap n with
    | none => 0
    | some m => passes rest m + 1

theorem ends (caps : List Nat) (n : Nat) : passes caps n ≤ n := by
  induction caps generalizing n with
  | nil => simp [passes]
  | cons cap rest ih =>
    cases n with
    | zero => simp [passes,next]
    | succ n =>
      have := ih (min n cap)
      simp only [passes,lesser]
      omega

-- The framing of what is sent comes from the body as it was read, never from a
-- received field.
inductive Body where
  | none
  | sized (n : Nat)
  | unknown
deriving DecidableEq

inductive Framing where
  | none
  | length (n : Nat)
  | chunked
  | close
deriving DecidableEq

-- `old` is a client that speaks HTTP/1.0. A request always goes out as HTTP/1.1.
def frame (old : Bool) : Body → Framing
  | .none => .none
  | .sized n => .length n
  | .unknown => if old then .close else .chunked

def reusable (old wantsClose : Bool) (b : Body) : Bool :=
  !old && !wantsClose && decide (frame old b ≠ .close)

theorem oldCloses (wantsClose : Bool) (b : Body) : reusable true wantsClose b = false := rfl

theorem noChunksToOld (b : Body) : frame true b ≠ .chunked := by
  cases b <;> simp [frame]

theorem requestEnds (b : Body) : frame false b ≠ .close := by
  cases b <;> simp [frame]

-- An origin connection may serve someone else only after both messages ended
-- and nothing followed the reply.
structure Exchange where
  requestSent : Bool
  replyEnded : Bool
  extra : Nat
  wantsClose : Bool

def share (e : Exchange) : Bool :=
  e.requestSent && e.replyEnded && e.extra == 0 && !e.wantsClose

theorem clean (e : Exchange) (h : share e = true) :
    e.requestSent = true ∧ e.replyEnded = true ∧ e.extra = 0 := by
  simp only [share,Bool.and_eq_true,beq_iff_eq] at h
  exact ⟨h.1.1.1,h.1.1.2,h.1.2⟩

end Proxy
#print axioms Proxy.stays
#print axioms Proxy.ours
#print axioms Proxy.written
#print axioms Proxy.order
#print axioms Proxy.erased
#print axioms Proxy.ends
#print axioms Proxy.lesser
#print axioms Proxy.noChunksToOld
#print axioms Proxy.requestEnds
#print axioms Proxy.clean
