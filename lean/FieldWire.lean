import SectionWire
namespace FieldWire
open StrictLine
abbrev Field := Bytes × Bytes

-- RFC 9110 section 5.6.2. Preserve original name case and value OWS.
def tchar (b : Octet) : Prop :=
  (48 ≤ b.val ∧ b.val ≤ 57) ∨ (65 ≤ b.val ∧ b.val ≤ 90) ∨
  (97 ≤ b.val ∧ b.val ≤ 122) ∨ b.val ∈ [33,35,36,37,38,39,42,43,45,46,94,95,96,124,126]

instance (b : Octet) : Decidable (tchar b) := by unfold tchar; infer_instance

theorem nameSafe (b : Octet) (h : tchar b) : b ≠ 58 ∧ allowed b := by
  simp [tchar] at h
  constructor
  · intro eq
    have val : b.val = 58 := congrArg Fin.val eq
    omega
  · unfold allowed; omega

def separate : Bytes → Option Field
  | [] => none
  | c::rest =>
    if c = 58 then some ([],rest)
    else if tchar c then (separate rest).map fun p => (c::p.1,p.2)
    else none

theorem separateIff (src n v : Bytes) :
    separate src = some (n,v) ↔ src = n ++ 58::v ∧ ∀ b ∈ n, tchar b := by
  induction src generalizing n with
  | nil => cases n <;> simp [separate]
  | cons c rest ih =>
    cases n with
    | nil =>
      by_cases h : c = 58
      · simp [separate,h]
      · simp [separate,h,Option.map_eq_some]
    | cons a as =>
      simp only [separate,List.cons_append,List.cons.injEq,List.forall_mem_cons]
      constructor
      · split
        · simp
        next neq =>
          split
          next token =>
            intro h
            obtain ⟨⟨ys,r⟩,eq,heq⟩ := Option.map_eq_some.mp h
            simp only [Prod.mk.injEq,List.cons.injEq] at heq
            obtain ⟨⟨rfl,rfl⟩,rfl⟩ := heq
            obtain ⟨w,t⟩ := (ih _).mp eq
            exact ⟨⟨rfl,w⟩,token,t⟩
          · simp
      · rintro ⟨⟨rfl,w⟩,token,t⟩
        rw [if_neg (nameSafe _ token).1,if_pos token,(ih _).mpr ⟨w,t⟩]
        rfl

def render (p : Field) := p.1 ++ 58 :: p.2

def wellFormed (p : Field) : Prop :=
  p.1 ≠ [] ∧ (∀ b ∈ p.1, tchar b) ∧ (∀ b ∈ p.2, allowed b)

def field (src : Bytes) : Option Field :=
  (separate src).bind fun p => if p.1 = [] then none else some p

theorem one (src : Bytes) (p : Field) :
    field src = some p ∧ src ≠ [] ∧ (∀ b ∈ src, allowed b) ↔
      src = render p ∧ wellFormed p := by
  rcases p with ⟨n,v⟩
  constructor
  · rintro ⟨h,_,valid⟩
    unfold field at h
    cases e : separate src with
    | none => simp [e] at h
    | some pair =>
      rw [e,Option.some_bind] at h
      split at h
      · contradiction
      next nonempty =>
        cases Option.some.inj h
        obtain ⟨w,t⟩ := (separateIff _ _ _).mp e
        exact ⟨w, nonempty, t, fun b hb => valid b (w ▸ List.mem_append_right _ (List.mem_cons_of_mem _ hb))⟩
  · rintro ⟨rfl,ne,t,vok⟩
    have e := (separateIff (n ++ 58::v) n v).mpr ⟨rfl,t⟩
    simp only [render,field,e,Option.some_bind,ne,if_false]
    refine ⟨trivial,by simp,?_⟩
    intro b hb
    rcases List.mem_append.mp hb with h | h
    · exact (nameSafe _ (t _ h)).2
    · rcases List.mem_cons.mp h with rfl | hv
      · decide
      · exact vok _ hv

def pairs : List Bytes → Option (List Field)
  | [] => some []
  | l::ls => (field l).bind fun p => (pairs ls).map (p :: ·)

theorem pairIff (l : Bytes) (ls : List Bytes) (p : Field) (ps : List Field) :
    pairs (l::ls) = some (p::ps) ↔ field l = some p ∧ pairs ls = some ps := by
  rw [pairs]
  cases field l <;> cases pairs ls <;> simp

theorem many (ls : List Bytes) (ps : List Field) :
    pairs ls = some ps ∧ SectionWire.valid ls ↔
      ls = ps.map render ∧ ∀ p ∈ ps, wellFormed p := by
  induction ls generalizing ps with
  | nil => cases ps <;> simp [pairs,SectionWire.valid]
  | cons l ls ih =>
    cases ps with
    | nil => rw [pairs]; cases field l <;> cases pairs ls <;> simp
    | cons p ps =>
      have step : SectionWire.valid (l::ls) ↔
          (l ≠ [] ∧ ∀ b ∈ l, allowed b) ∧ SectionWire.valid ls := by
        simp [SectionWire.valid]
      rw [pairIff,step,and_and_and_comm,one,ih]
      simp only [List.map_cons,List.cons.injEq,List.forall_mem_cons,and_and_and_comm]

def read (f : Table) (slots budget : Nat) (src : Bytes) :=
  (SectionWire.parse f (slots+1) budget src).bind fun p =>
    (pairs p.1).map (fun fs => (fs,p.2))

def write (ps : List Field) := SectionWire.encode (ps.map render)

def spec (slots budget : Nat) (src : Bytes) (ps : List Field) (tail : Bytes) : Prop :=
  src = write ps ++ tail ∧ (∀ p ∈ ps, wellFormed p) ∧
    Sections.fits ⟨budget,slots⟩ ((ps.map render).map List.length)

theorem exact (f : Table) (eq : f = decision) (slots budget : Nat)
    (src : Bytes) (ps : List Field) (tail : Bytes) :
    read f slots budget src = some (ps,tail) ↔ spec slots budget src ps tail := by
  unfold read
  constructor
  · intro h
    obtain ⟨⟨ls,r⟩,parsed,hp⟩ := Option.bind_eq_some.mp h
    obtain ⟨ys,hys,e⟩ := Option.map_eq_some.mp hp
    change (ys,r) = (ps,tail) at e
    cases e
    obtain ⟨srcEq,ok,fit⟩ := (SectionWire.exact _ eq _ _ _ _ _).mp parsed
    obtain ⟨rfl,valid⟩ := (many ls ps).mp ⟨hys,ok⟩
    exact ⟨srcEq,valid,fit⟩
  · rintro ⟨wire,valid,fit⟩
    obtain ⟨parsed,ok⟩ := (many (ps.map render) ps).mpr ⟨rfl,valid⟩
    rw [(SectionWire.exact f eq slots budget src (ps.map render) tail).mpr ⟨wire,ok,fit⟩]
    simp [parsed]

#print axioms separateIff
#print axioms exact
end FieldWire
