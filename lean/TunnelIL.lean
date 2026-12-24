import Authority
import TunnelBytes

namespace TunnelIL
open TunnelBytes

-- ldarg.0, ldfld host, brtrue.s +6, newobj InvalidDataException, throw.
-- True means that execution reaches the instruction following this block.
def eval (value : Option String) : List Nat → Option Bool
  | [2,0x7b,a,b,c,d,0x2d,6,0x73,e,f,g,h,0x7a] =>
    if [a,b,c,d] = host ∧ [e,f,g,h] = invalid then some value.isSome else none
  | _ => none

def rejection : List Nat → Option Nat
  | [0x20,a,b,0,0,0x73,c,d,e,f,0x7a] =>
    if [c,d,e,f] = reject then some (a + 256*b) else none
  | _ => none

theorem reads (v : Option String) : eval v check = some v.isSome := by rfl
theorem reason : rejection refuse = some 403 := by rfl
theorem noBypass : interior = [] := by decide

def zone := preds.map Prod.fst
def crossing (s t : Nat) := s = TunnelBytes.guard + 6 ∧ t = TunnelBytes.guard + 14
theorem cut : ∀ row ∈ preds, ∀ s ∈ row.2, s ∈ zone ∨ crossing s row.1 := by
  unfold zone crossing
  decide +kernel

theorem noEntry : ∀ r ∈ roots, r ∉ zone := by decide +kernel
theorem inside : site + 10 ∈ zone := by decide

-- Overapproximate control flow outside this region. A step entering
-- the region must be in the extracted predecessors. A step across
-- the particular conditional must satisfy its decoded branch condition.
inductive Path (v : Option String) : Nat → Prop where
  | root (r : Nat) : r ∈ roots → Path v r
  | step {s t : Nat} : Path v s →
      (t ∈ zone → ∃ row ∈ preds, row.1 = t ∧ s ∈ row.2) →
      (crossing s t → eval v check = some true) → Path v t

theorem nonnull {v : Option String} {p : Nat} (path : Path v p) (h : p ∈ zone) :
    v.isSome = true := by
  induction path with
  | root r hr => exact False.elim (noEntry r hr h)
  | step _ pred cond ih =>
    obtain ⟨row,r,rfl,hs⟩ := pred h
    rcases cut row r _ hs with inZone | cross
    · exact ih inZone
    · simpa [reads] using cond cross

-- Assumption at the model boundary. Only a single validated Host
-- leaves a non-null string in the caller on this request.
def projected (fs : List Authority.Field) : Option String :=
  match Authority.scan .missing fs with
  | .one h => some h
  | _ => none

theorem destinationDenial (fs : List Authority.Field)
    (path : Path (projected fs) (site + 10)) :
    rejection refuse = some 403 ∧ ∃ h, Authority.hosts fs = [some h] := by
  refine ⟨reason,?_⟩
  have present := nonnull path inside
  unfold projected at present
  cases e : Authority.scan .missing fs with
  | one h => exact ⟨h,(Authority.acceptsExactlyOne fs h).mp e⟩
  | missing | rejected => simp [e] at present

#print axioms noBypass
#print axioms cut
#print axioms destinationDenial
end TunnelIL
