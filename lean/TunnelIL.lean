import Authority
import TunnelBytes

namespace TunnelIL
open TunnelBytes

-- ldloc.s host, brtrue.s to the end. Then ldloc.s legacy, brtrue.s over
-- newobj InvalidDataException and throw. Last ldstr and stloc.s host.
-- True means that execution reaches the instruction following this block.
def eval (value : Option String) (old : Bool) : List Nat → Option Bool
  | [0x11,a,0x2d,17,0x11,b,0x2d,6,0x73,e,f,g,h,0x7a,0x72,_,_,_,_,0x13,c] =>
    if a = host ∧ b = legacy ∧ c = host ∧ [e,f,g,h] = invalid then
      some (value.isSome || old) else none
  | _ => none

def rejection : List Nat → Option Nat
  | [0x20,a,b,0,0,0x73,c,d,e,f,0x7a] =>
    if [c,d,e,f] = reject then some (a + 256*b) else none
  | _ => none

theorem reads (v : Option String) (old : Bool) : eval v old check = some (v.isSome || old) := by rfl
theorem reason : rejection refuse = some 403 := by rfl
theorem noBypass : interior = [] := by decide

def zone := preds.map Prod.fst
-- Any step from the block to the instruction after it.
def crossing (s t : Nat) := TunnelBytes.guard ≤ s ∧ s < TunnelBytes.after ∧ t = TunnelBytes.after
theorem cut : ∀ row ∈ preds, ∀ s ∈ row.2, s ∈ zone ∨ crossing s row.1 := by
  unfold zone crossing
  decide +kernel

theorem noEntry : ∀ r ∈ roots, r ∉ zone := by decide +kernel
theorem inside : site + 10 ∈ zone := by decide

-- Overapproximate control flow outside this region. A step entering
-- the region must be in the extracted predecessors. A step across
-- the Host block must satisfy its decoded branch condition.
inductive Path (v : Option String) (old : Bool) : Nat → Prop where
  | root (r : Nat) : r ∈ roots → Path v old r
  | step {s t : Nat} : Path v old s →
      (t ∈ zone → ∃ row ∈ preds, row.1 = t ∧ s ∈ row.2) →
      (crossing s t → eval v old check = some true) → Path v old t

theorem nonnull {v : Option String} {old : Bool} {p : Nat} (path : Path v old p) (h : p ∈ zone) :
    (v.isSome || old) = true := by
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

-- HTTP/1.0 did not require Host. Any other request that reaches the
-- 403 had exactly one valid Host.
theorem destinationDenial (fs : List Authority.Field) (old : Bool)
    (path : Path (projected fs) old (site + 10)) :
    rejection refuse = some 403 ∧ (old = true ∨ ∃ h, Authority.hosts fs = [some h]) := by
  refine ⟨reason,?_⟩
  have present := nonnull path inside
  unfold projected at present
  cases old with
  | true => exact .inl rfl
  | false =>
    right
    cases e : Authority.scan .missing fs with
    | one h => exact ⟨h,(Authority.acceptsExactlyOne fs h).mp e⟩
    | missing | rejected => simp [e] at present

#print axioms noBypass
#print axioms cut
#print axioms destinationDenial
end TunnelIL
