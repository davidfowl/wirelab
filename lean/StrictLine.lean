import Std
namespace StrictLine
abbrev Octet := Fin 256
abbrev Bytes := List Octet

-- 0 rejects, 1 appends content, 2 waits for LF, 3 finishes.
def classify (b : Nat) (after : Bool) : Nat :=
  if after then if b = 10 then 3 else 0
  else if b = 13 then 2
  else if b = 9 ∨ (32 ≤ b ∧ b ≠ 127) then 1 else 0

def cells := (List.range 512).map fun i => classify (i / 2) (i % 2 == 1)

-- Independent grammar, with visible ASCII and obs-text as separate ranges.
abbrev allowed (b : Octet) : Prop :=
  b.val = 9 ∨ (32 ≤ b.val ∧ b.val ≤ 126) ∨ 128 ≤ b.val

def grammar (cap : Nat) (src content tail : Bytes) : Prop :=
  src = content ++ [13,10] ++ tail ∧ content.length ≤ cap ∧ ∀ b ∈ content, allowed b

inductive State where
  | scan (rev : Bytes)
  | cr (rev : Bytes)
  | done (content suffix : Bytes)
  | bad
  deriving DecidableEq

abbrev Table := Octet → Bool → Nat

def advance (f : Table) (cap : Nat) : State → Octet → State
  | .scan rev, b =>
    if f b false = 2 then .cr rev
    else if f b false = 1 ∧ rev.length < cap then .scan (b :: rev)
    else .bad
  | .cr rev, b => if f b true = 3 then .done rev.reverse [] else .bad
  | .done line rest, b => .done line (rest ++ [b])
  | .bad, _ => .bad

def feed (f : Table) (cap : Nat) (s : State) (src : Bytes) :=
  src.foldl (advance f cap) s

theorem split (f : Table) (cap : Nat) (s : State) (x y : Bytes) :
    feed f cap s (x ++ y) = feed f cap (feed f cap s x) y := List.foldl_append

def decision : Table := fun b => classify b.val

theorem crIff (b : Octet) : decision b false = 2 ↔ b = 13 := by
  rw [Fin.ext_iff]
  change (if b.val = 13 then 2 else if b.val = 9 ∨ (32 ≤ b.val ∧ b.val ≠ 127) then 1 else 0 : Nat) = 2 ↔ b.val = 13
  split
  · simp_all
  · split <;> simp_all

theorem lfIff (b : Octet) : decision b true = 3 ↔ b = 10 := by
  rw [Fin.ext_iff]
  change (if b.val = 10 then 3 else 0 : Nat) = 3 ↔ b.val = 10
  split <;> simp_all

theorem textIff (b : Octet) : decision b false = 1 ↔ allowed b := by
  change (if b.val = 13 then 2 else if b.val = 9 ∨ (32 ≤ b.val ∧ b.val ≠ 127) then 1 else 0 : Nat) = 1 ↔ _
  unfold allowed
  split
  · omega
  · split <;> omega

theorem failed (f : Table) (cap : Nat) (xs : Bytes) : feed f cap .bad xs = .bad := by
  induction xs with
  | nil => rfl
  | cons x xs ih => exact ih

theorem done (f : Table) (cap : Nat) (xs l s : Bytes) :
    feed f cap (.done l s) xs = .done l (s ++ xs) := by
  induction xs generalizing s with
  | nil => simp [feed]
  | cons x xs ih =>
    change feed f cap (.done l (s ++ [x])) xs = _
    rw [ih,List.append_assoc]; rfl

theorem afterCR (cap : Nat) (xs rev line tail : Bytes) :
    feed decision cap (.cr rev) xs = .done line tail ↔
    line = rev.reverse ∧ xs = 10 :: tail := by
  cases xs with
  | nil => simp [feed]
  | cons x xs =>
    change feed decision cap (advance decision cap (.cr rev) x) xs = _ ↔ _
    simp only [advance,lfIff]
    by_cases h : x = 10 <;> simp [h,done,failed] <;> simp [eq_comm]

theorem scanIff (cap : Nat) (xs rev line tail : Bytes) (bound : rev.length ≤ cap) :
    feed decision cap (.scan rev) xs = .done line tail ↔
      ∃ more, line = rev.reverse ++ more ∧ grammar (cap-rev.length) xs more tail := by
  induction xs generalizing rev with
  | nil =>
    simp [feed,grammar]
  | cons x xs ih =>
    change feed decision cap (advance decision cap (.scan rev) x) xs = _ ↔ _
    constructor
    · intro h
      simp only [advance,crIff,textIff] at h
      split at h
      next hx =>
        obtain ⟨a,b⟩ := (afterCR ..).mp h
        exact ⟨[],by simpa using a,by simp [hx,b],by simp,by simp⟩
      next =>
        split at h
        next good =>
          obtain ⟨more,a,b,c,d⟩ := (ih (x::rev) (by simp; omega)).mp h
          exact ⟨x::more,by simpa using a,by simp [b],by simp at c ⊢; omega,
            by exact List.forall_mem_cons.mpr ⟨good.1,d⟩⟩
        next => simp [failed] at h
    · rintro ⟨more,a,b,c,d⟩
      cases more with
      | nil =>
        simp at a b
        obtain ⟨rfl,rfl⟩ := b
        simp [advance,crIff,afterCR,a]
      | cons y ys =>
        simp at b c d
        obtain ⟨rfl,rfl⟩ := b
        have neq : x ≠ 13 := by
          intro h
          subst x
          have impossible := d.1
          exact (by decide : ¬allowed 13) impossible
        simp only [advance,crIff,neq,if_false,textIff,d.1,true_and,if_pos (show rev.length < cap by omega)]
        apply (ih _ (by simp; omega)).mpr
        exact ⟨ys,by simpa using a,by simp,by simp; omega,d.2⟩

theorem exact (cap : Nat) (src line tail : Bytes) :
    feed decision cap (.scan []) src = .done line tail ↔ grammar cap src line tail := by
  simpa using scanIff cap src [] line tail (by simp)

#print axioms exact
end StrictLine
