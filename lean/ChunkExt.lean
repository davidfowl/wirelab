import Std
namespace ChunkExt

inductive Sym where
  | bad | ws | semi | eq | tok | quote | slash | other
  deriving DecidableEq, Repr
open Sym

def classify (b : Nat) : Sym :=
  if b = 9 ∨ b = 32 then ws
  else if b < 32 ∨ b = 127 then bad
  else if b = 59 then semi else if b = 61 then eq
  else if b = 34 then quote else if b = 92 then slash
  else if (48 ≤ b ∧ b ≤ 57) ∨ (65 ≤ b ∧ b ≤ 90) ∨ (97 ≤ b ∧ b ≤ 122) ∨
    b ∈ [33,35,36,37,38,39,42,43,45,46,94,95,96,124,126] then tok else other

-- Grammar combinators. Concatenation splits a word at an arbitrary position.
abbrev Word := List Sym
abbrev Lang := Word → Prop
def atom (s : Sym) : Lang := fun w => w = [s]
def charOf (p : Sym → Prop) : Lang := fun w => ∃ s, w = [s] ∧ p s
def cat (a b : Lang) : Lang := fun w => ∃ x y, w = x ++ y ∧ a x ∧ b y
def alt (a b : Lang) : Lang := fun w => a w ∨ b w
def eps : Lang := fun w => w = []
inductive star (a : Lang) : Word → Prop
  | zero : star a []
  | more (s : Sym) (x y : Word) : a (s::x) → star a y → star a (s :: (x ++ y))

infixr:65 " ⋄ " => cat
infixr:60 " ⊔ₗ " => alt

-- RFC 9112 §7.1.1 with token and quoted-string from RFC 9110 §5.6.
def bws := star (atom ws)
def token := atom tok ⋄ star (atom tok)
def qd := charOf (fun s => s ≠ bad ∧ s ≠ quote ∧ s ≠ slash)
def escaped := atom slash ⋄ charOf (· ≠ bad)
def content := star (qd ⊔ₗ escaped)
def quoted := atom quote ⋄ content ⋄ atom quote
def value := token ⊔ₗ quoted
def assignment := bws ⋄ atom eq ⋄ bws ⋄ value
def member := bws ⋄ atom semi ⋄ bws ⋄ token ⋄ (eps ⊔ₗ assignment)
def grammar := star member

-- Right languages for the incremental scanner, written with grammar productions.
inductive State where
  | boundary | gap | leading | name | namedGap | rhs | bare | string | pair | dead
  deriving Repr, DecidableEq
open State

def next : State → Sym → State
  | boundary, ws | gap, ws | bare, ws => gap
  | boundary, semi | gap, semi | name, semi | namedGap, semi | bare, semi => leading
  | leading, ws => leading
  | leading, tok | name, tok => name
  | name, ws | namedGap, ws => namedGap
  | name, eq | namedGap, eq | rhs, ws => rhs
  | rhs, tok | bare, tok => bare
  | rhs, quote => string
  | string, quote => boundary
  | string, slash => pair
  | string, bad | pair, bad => dead
  | string, _ | pair, _ => string
  | _, _ => dead

def final : State → Bool
  | boundary | name | bare => true
  | _ => false

def right : State → Lang
  | boundary => grammar
  | gap => member ⋄ grammar
  | leading => bws ⋄ token ⋄ (eps ⊔ₗ assignment) ⋄ grammar
  | name => star (atom tok) ⋄ (eps ⊔ₗ assignment) ⋄ grammar
  | namedGap => (member ⊔ₗ assignment) ⋄ grammar
  | rhs => bws ⋄ value ⋄ grammar
  | bare => star (atom tok) ⋄ grammar
  | string => content ⋄ atom quote ⋄ grammar
  | pair => charOf (· ≠ bad) ⋄ content ⋄ atom quote ⋄ grammar
  | dead => fun _ => False

@[simp] theorem catNil (a b : Lang) : (a ⋄ b) [] ↔ a [] ∧ b [] := by simp [cat,and_assoc]
@[simp] theorem starNil (a : Lang) : star a [] ↔ True := iff_true_intro .zero
theorem starCons (a : Lang) (s : Sym) (w : Word) :
    star a (s::w) ↔ ∃ x y, w = x ++ y ∧ a (s::x) ∧ star a y := by
  constructor
  · intro h; cases h with | more _ x y hx hy => exact ⟨x,y,rfl,hx,hy⟩
  · rintro ⟨x,y,rfl,hx,hy⟩; exact .more _ _ _ hx hy

theorem catCons (a b : Lang) (s : Sym) (w : Word) :
    (a ⋄ b) (s::w) ↔ (a [] ∧ b (s::w)) ∨ ((fun x => a (s::x)) ⋄ b) w := by
  constructor
  · rintro ⟨x,y,h,ha,hb⟩
    cases x with
    | nil => simp at h; subst y; exact .inl ⟨ha,hb⟩
    | cons c xs =>
      simp at h; obtain ⟨rfl,rfl⟩ := h
      exact .inr ⟨xs,y,rfl,ha,hb⟩
  · rintro (⟨h,g⟩|⟨x,y,rfl,h,g⟩)
    · exact ⟨[],s::w,rfl,h,g⟩
    · exact ⟨s::x,y,rfl,h,g⟩

def deriv (s : Sym) (a : Lang) : Lang := fun w => a (s::w)
def empty : Lang := fun _ => False
def guardL (p : Prop) (a : Lang) : Lang := fun w => p ∧ a w

theorem catD (s : Sym) (a b : Lang) :
    deriv s (a ⋄ b) = (deriv s a ⋄ b) ⊔ₗ guardL (a []) (deriv s b) := by
  funext w; apply propext; exact (catCons a b s w).trans or_comm
theorem starD (s : Sym) (a : Lang) : deriv s (star a) = deriv s a ⋄ star a := by
  funext w; apply propext; exact starCons a s w
theorem altD (s : Sym) (a b : Lang) : deriv s (a ⊔ₗ b) = deriv s a ⊔ₗ deriv s b := rfl
theorem epsD (s : Sym) : deriv s eps = empty := by funext w; simp [deriv,eps,empty]
theorem atomD (s t : Sym) : deriv s (atom t) = guardL (s=t) eps := by
  funext w; simp [deriv,atom,guardL,eps]
theorem charD (s : Sym) (p : Sym → Prop) : deriv s (charOf p) = guardL (p s) eps := by
  funext w; simp [deriv,charOf,guardL,eps,and_assoc]; exact and_comm
@[simp] theorem yes (a : Lang) : guardL True a = a := by funext w; simp [guardL]
@[simp] theorem no (a : Lang) : guardL False a = empty := by funext w; simp [guardL,empty]
@[simp] theorem leftEmpty (a : Lang) : empty ⊔ₗ a = a := by funext w; simp [alt,empty]
@[simp] theorem rightEmpty (a : Lang) : a ⊔ₗ empty = a := by funext w; simp [alt,empty]
@[simp] theorem catEmpty (a : Lang) : empty ⋄ a = empty := by funext w; simp [cat,empty]
@[simp] theorem catEps (a : Lang) : eps ⋄ a = a := by
  funext w; apply propext; constructor
  · rintro ⟨x,y,h,hx,hy⟩; change x = [] at hx; subst x; simp at h; exact h.symm ▸ hy
  · intro h; exact ⟨[],w,rfl,rfl,h⟩
@[simp] theorem altNil (a b : Lang) : (a ⊔ₗ b) [] ↔ a [] ∨ b [] := Iff.rfl
@[simp] theorem epsNil : eps [] ↔ True := by simp [eps]
@[simp] theorem atomNil (s : Sym) : atom s [] ↔ False := by simp [atom]
@[simp] theorem charNil (p : Sym → Prop) : charOf p [] ↔ False := by simp [charOf]
theorem assoc (a b c : Lang) : (a ⋄ b) ⋄ c = a ⋄ b ⋄ c := by
  funext w; apply propext
  constructor
  · rintro ⟨_,z,rfl,⟨x,y,rfl,h,g⟩,k⟩
    exact ⟨x,y++z,List.append_assoc _ _ _,h,y,z,rfl,g,k⟩
  · rintro ⟨x,_,rfl,h,⟨y,z,rfl,g,k⟩⟩
    exact ⟨x++y,z,(List.append_assoc _ _ _).symm,⟨x,y,rfl,h,g⟩,k⟩
theorem distrib (a b c : Lang) : (a ⊔ₗ b) ⋄ c = (a ⋄ c) ⊔ₗ (b ⋄ c) := by
  funext w; simp [cat,alt,or_and_right,and_or_left,exists_or]

theorem accepts (q : State) : final q = true ↔ right q [] := by
  cases q <;> simp [final,right,grammar,member,token,bws,assignment,content,value,quoted]

set_option maxHeartbeats 5000000 in
theorem derivative (q : State) (s : Sym) : deriv s (right q) = right (next q s) := by
  cases q <;> cases s <;>
    simp [right,next,grammar,member,bws,assignment,token,value,quoted,content,escaped,qd,
      catD,altD,starD,atomD,charD,epsD,assoc,distrib] <;> rfl

theorem exactSyntax (q : State) (w : Word) :
    final (w.foldl next q) = true ↔ right q w := by
  induction w generalizing q with
  | nil => exact accepts q
  | cons s rest ih =>
    rw [List.foldl_cons,ih,← derivative]
    rfl

def scan (q : State) (bytes : List Nat) := (bytes.map classify).foldl next q
theorem segmentation (q : State) (reads : List (List Nat)) :
    reads.foldl scan q = scan q reads.flatten := by
  induction reads generalizing q with
  | nil => rfl
  | cons x xs ih => rw [List.foldl_cons,ih]; simp [scan]

theorem exactReads (reads : List (List Nat)) :
    final (reads.foldl scan boundary) = true ↔ grammar (reads.flatten.map classify) := by
  rw [segmentation,scan,exactSyntax]; rfl

def states := [boundary,gap,leading,name,namedGap,rhs,bare,string,pair,dead]
def symbols := [bad,ws,semi,eq,tok,quote,slash,other]
def idx (q : State) := states.idxOf q
def sym (s : Sym) := symbols.idxOf s
def classes := (List.range 256).map (fun b => sym (classify b))
-- Column 8 asks for the end-of-line decision. Column 9 is reserved.
def cell (row col : Nat) :=
  let q := states[row]?.getD dead
  if col = 8 then (if final q then 0 else 9)
  else idx (next q (symbols[col]?.getD bad))
def cells := (List.range 100).map (fun k => cell (k/10) (k%10))

#print axioms derivative
#print axioms exactReads
end ChunkExt
