import Std
namespace TagSyntax
abbrev Byte := Fin 256
abbrev Bytes := List Byte
abbrev Table := Byte → Nat

def classify (b : Nat) : Nat :=
  if b = 34 then 2 else if b < 33 ∨ b = 127 then 0 else 1

def cells := (List.range 256).map classify

-- Independent ABNF for etagc (RFC 9110 section 8.8.3).
abbrev legal (b : Byte) := b.val = 33 ∨ (35 ≤ b.val ∧ b.val ≤ 126) ∨ 128 ≤ b.val

def column (b : Byte) := classify b.val

theorem dataIff (b : Byte) : column b = 1 ↔ legal b := by
  unfold column classify legal
  split
  · omega
  · split <;> omega

theorem endIff (b : Byte) : column b = 2 ↔ b = 34 := by
  rw [Fin.ext_iff]
  change classify b.val = 2 ↔ b.val = 34
  unfold classify
  split <;> simp_all
  split <;> simp

-- At the octet after the opening quote. Keep the entire unconsumed suffix.
def scan (t : Table) : Bytes → Option (Bytes × Bytes)
  | [] => none
  | b :: rest =>
    if t b = 2 then some ([],rest)
    else if t b = 1 then (scan t rest).map fun (xs,tail) => (b :: xs,tail)
    else none

theorem sound (src value tail : Bytes) (h : scan column src = some (value,tail)) :
    src = value ++ 34 :: tail ∧ ∀ b ∈ value, legal b := by
  induction src generalizing value with
  | nil => contradiction
  | cons b rest ih =>
    simp only [scan,endIff,dataIff] at h
    split at h
    · simp at h
      obtain ⟨rfl,rfl⟩ := h
      simp_all
    · split at h
      next hb =>
        cases e : scan column rest with
        | none => simp [e] at h
        | some pair =>
          obtain ⟨more,left⟩ := pair
          simp [e] at h
          obtain ⟨rfl,rfl⟩ := h
          obtain ⟨eq,well⟩ := ih more e
          exact ⟨by simp [eq], List.forall_mem_cons.mpr ⟨hb,well⟩⟩
      next => contradiction

theorem complete (value tail : Bytes) (h : ∀ b ∈ value, legal b) :
    scan column (value ++ 34 :: tail) = some (value,tail) := by
  induction value with
  | nil => rfl
  | cons b rest ih =>
    obtain ⟨hb,hr⟩ := List.forall_mem_cons.mp h
    have ne : b ≠ 34 := by
      intro eq
      exact (by decide : ¬legal 34) (eq ▸ hb)
    simp [scan,endIff,dataIff,ne,hb,ih hr]

def opening (weak : Bool) : Bytes := if weak then [87,47,34] else [34]
def parse (t : Table) (weak : Bool) (src : Bytes) :=
  let p := opening weak
  if src.take p.length = p then scan t (src.drop p.length) else none

theorem exact (weak : Bool) (src value tail : Bytes) :
    parse column weak src = some (value,tail) ↔
    src = opening weak ++ (value ++ 34 :: tail) ∧ ∀ b ∈ value, legal b := by
  constructor
  · intro h
    simp only [parse] at h
    split at h
    next eq =>
      obtain ⟨e,v⟩ := sound _ _ _ h
      exact ⟨by rw [← e]; exact (List.take_append_drop (opening weak).length src).symm.trans (by rw [eq]), v⟩
    next => contradiction
  · rintro ⟨rfl,h⟩
    simp [parse,complete value tail h]
#print axioms exact
end TagSyntax
