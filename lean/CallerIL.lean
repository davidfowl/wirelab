import CapabilityIL
import CallerBytes
namespace CallerIL
open CallerBytes

inductive Result where
  | proceed
  | raise (status : Nat)
  deriving DecidableEq

-- Restricted ECMA-335 basic block. The call consumes the two arguments
-- already on the stack. A short branch skips eight bytes from its end.
-- The alternative constructs Rejection with the same saved value and throws.
def eval (status : Nat) : List Nat → Option Result
  | [0x28,a,b,c,d, 0x13,x, 0x11,y, 0x2c,offset, 0x11,z, 0x73,e,f,g,h, 0x7a] =>
    if [a,b,c,d] = lookupToken ∧ [e,f,g,h] = constructor ∧
       x = y ∧ y = z ∧ offset = 8 then
      if status = 0 then some .proceed else some (.raise status)
    else none
  | _ => none

theorem savedResult (n : Nat) :
    eval n block = some (if n = 0 then .proceed else .raise n) := by
  change (if n = 0 then some Result.proceed else some (.raise n)) = _
  split <;> rfl

-- ldarg.0 / ldfld mode, ldarg.0 / ldflda chain, call get_Unsupported,
-- ldc.i4.0 / cgt.un. The field tokens come from the Select store and
-- Finish receiver. The Boolean getter result is a classified input.
def prepare (m : Nat) (u : Bool) : List Nat → Option (Nat × Bool)
  | [2,0x7b,a,b,c,d,2,0x7c,e,f,g,h,0x28,i,j,k,l,0x16,0xfe,3] =>
    if [a,b,c,d] = modeField ∧ [e,f,g,h] = chainField ∧ [i,j,k,l] = getter then
      some (m,decide (0 < u.toNat))
    else none
  | _ => none

theorem arguments (m : Nat) (u : Bool) : prepare m u inputs = some (m,u) := by
  cases u <;> rfl

def caller (ls : List (List Codings.Token)) (cl : Wire.Length) :=
  (Admission.compiled ls cl).bind fun m =>
    (prepare m (ls.flatten.any (· == .other)) inputs).bind fun args =>
      (CapabilityIL.lookup args.1 args.2).bind fun status => eval status block

theorem wireUp (ls : List (List Codings.Token)) (cl : Wire.Length) :
    caller ls cl = (CapabilityIL.run ls cl).bind (fun status => eval status block) := by
  unfold caller CapabilityIL.run
  cases Admission.compiled ls cl <;> simp [arguments]

theorem admitted (ls : List (List Codings.Token)) (cl : Wire.Length) :
    caller ls cl = some .proceed ↔ cl = .absent ∧ ls.flatten = [.chunk] := by
  rw [wireUp,CapabilityIL.agreement,Option.some_bind,savedResult,← Admission.readIff]
  cases Admission.admit ls cl <;> decide

theorem refuses (ls : List (List Codings.Token)) (cl : Wire.Length) :
    caller ls cl = some (.raise 501) ↔
      Admission.usable ls cl ∧ Codings.Token.other ∈ ls.flatten := by
  rw [wireUp,CapabilityIL.agreement,Option.some_bind,savedResult,← Admission.unsupportedIff]
  cases Admission.admit ls cl <;> decide

theorem malformed (ls : List (List Codings.Token)) (cl : Wire.Length) :
    caller ls cl = some (.raise 400) ↔ ¬Admission.usable ls cl := by
  rw [wireUp,CapabilityIL.agreement,Option.some_bind,savedResult,← Admission.rejectIff]
  cases Admission.admit ls cl <;> decide

-- Each exported node includes all its normal predecessors. Resume dispatch
-- goes through the entry switch. Treat handlers and filters as extra roots.
def zone := preds.map Prod.fst
def gate (s t : Nat) : Prop := s = start+9 ∧ t = start+19

theorem cut :
    ∀ row ∈ preds, ∀ s ∈ row.2, s ∈ zone ∨ gate s row.1 := by
  unfold gate zone
  decide +kernel

theorem noEntry : ∀ r ∈ roots, r ∉ zone := by decide +kernel
theorem noJumpIntoGuard : interior = [] := by decide
theorem writeInside : writeSite ∈ zone := by decide

-- A path starts at a method/handler entry. For every edge ending inside
-- the zone, the predecessor must occur in its exported row.
def edge (s t : Nat) : Prop :=
  t ∈ zone → ∃ row ∈ preds, row.1 = t ∧ s ∈ row.2

inductive Avoids : Nat → Prop where
  | root (r : Nat) : r ∈ roots → Avoids r
  | step {s t : Nat} : Avoids s → edge s t → ¬gate s t → Avoids t

theorem outside {n : Nat} (path : Avoids n) : n ∉ zone := by
  induction path with
  | root r hr => exact noEntry r hr
  | step _ e skipped ih =>
    intro inside
    obtain ⟨row,hr,rfl,hs⟩ := e inside
    exact (cut row hr _ hs).elim ih skipped

theorem mustCross : ¬Avoids writeSite := fun p => outside p writeInside
-- Scope the dynamic claim to a single classified request. A path may
-- traverse the zero edge only when this invocation returned proceed.
inductive Path (result : Option Result) : Nat → Prop where
  | root (r : Nat) : r ∈ roots → Path result r
  | step {s t : Nat} : Path result s → edge s t →
      (gate s t → result = some .proceed) → Path result t

theorem continuationRequiresSuccess {n : Nat} {result : Option Result}
    (p : Path result n) (h : result ≠ some .proceed) : Avoids n := by
  induction p with
  | root r hr => exact .root r hr
  | step _ e pass ih => exact .step ih e (fun crossing => h (pass crossing))

theorem safeInvitation (ls : List (List Codings.Token)) (cl : Wire.Length)
    (p : Path (caller ls cl) writeSite) :
    cl = .absent ∧ ls.flatten = [.chunk] := by
  apply (admitted ls cl).mp
  apply Classical.byContradiction
  intro bad
  exact mustCross (continuationRequiresSuccess p bad)

end CallerIL
#print axioms CallerIL.admitted
#print axioms CallerIL.refuses
#print axioms CallerIL.malformed
#print axioms CallerIL.mustCross
#print axioms CallerIL.safeInvitation
