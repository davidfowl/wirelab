import Authority
import ByteRanges

namespace Port
open Authority
-- Missing colon, empty suffix and a checked string of decimal digits.
abbrev Spelling := Option (List (Fin 10))

def resolve (defaultValue : Option Nat) : Spelling → Option Nat
  | none | some [] => defaultValue
  | some (d::ds) =>
    let value := ByteRanges.bounded 65536 0 (d::ds)
    if value ≤ 65535 then some value else none

theorem explicit (fallback : Option Nat) (d : Fin 10) (ds : List (Fin 10)) (n : Nat) :
    resolve fallback (some (d::ds)) = some n ↔
      ByteRanges.number 0 (d::ds) = n ∧ n ≤ 65535 := by
  have clip := ByteRanges.clipped 65536 0 (d::ds)
  rw [show min 65536 0 = 0 by rfl] at clip
  simp only [resolve,clip]
  split <;> simp <;> omega

theorem ordinary (s : Scheme) (h : List Nat) :
    resolve (some (defaultPort s)) (some []) = some (defaultPort s) ∧
    key s h (resolve (some (defaultPort s)) (some [])) = key s h none := by
  exact ⟨rfl,(defaultEquivalent s h).symm⟩

theorem noDefault (p : Spelling) (n : Nat) :
    resolve none p = some n ↔
      ∃ d ds, p = some (d::ds) ∧ ByteRanges.number 0 (d::ds) = n ∧ n ≤ 65535 := by
  cases p with
  | none => simp [resolve]
  | some ds => cases ds with
    | nil => simp [resolve]
    | cons d ds =>
      rw [explicit]
      constructor
      · exact fun h => ⟨d,ds,rfl,h⟩
      · rintro ⟨x,xs,e,h⟩
        cases e
        exact h

-- Subject to all other framing and handoff preconditions. The permission
-- predicate includes the raw target and actual Host, beyond the numeric port.
def eligible (fs : List Field) (p : Spelling) (allow : String → Nat → Bool) : Bool :=
  match scan .missing fs, resolve none p with
  | .one h, some n => allow h n
  | _, _ => false

theorem permits (fs : List Field) (p : Spelling) (allow : String → Nat → Bool) :
    eligible fs p allow = true ↔ ∃ h d ds,
      hosts fs = [some h] ∧ p = some (d::ds) ∧
      ByteRanges.number 0 (d::ds) ≤ 65535 ∧ allow h (ByteRanges.number 0 (d::ds)) = true := by
  constructor
  · unfold eligible
    split
    · rename_i h n a b
      obtain ⟨d,ds,hp,eq,lim⟩ := (noDefault p n).mp b
      subst n
      exact fun ok => ⟨h,d,ds,(acceptsExactlyOne fs h).mp a,hp,lim,ok⟩
    · simp
  · rintro ⟨h,d,ds,hh,hp,lim,ok⟩
    have port := (noDefault p (ByteRanges.number 0 (d::ds))).mpr ⟨d,ds,hp,rfl,lim⟩
    simp [eligible,(acceptsExactlyOne fs h).mpr hh,port,ok]

#print axioms ordinary
#print axioms noDefault
#print axioms permits
-- The project uses 400 for a local Host mismatch and 403 only for
-- a different destination. No framing, Expect or version error here.
inductive Result where
  | bad | forbidden | grant
  deriving DecidableEq
open Result

def status (fs : List Field) (p : Spelling) (localTarget : Bool)
    (matchesHost : String → Bool) : Result :=
  match scan .missing fs, resolve none p with
  | .one h, some _ =>
    if !localTarget then forbidden else if matchesHost h then grant else bad
  | _, _ => bad

-- Moving the destination check earlier preserves the binary grant predicate.
def early (fs : List Field) (p : Spelling) (localTarget : Bool)
    (matchesHost : String → Bool) : Result :=
  if !localTarget && (resolve none p).isSome then forbidden else status fs p localTarget matchesHost

theorem sameGrant (fs : List Field) (p : Spelling) (t : Bool) (m : String → Bool) :
    early fs p t m = grant ↔ status fs p t m = grant := by
  unfold early status
  cases t <;> cases scan .missing fs <;> cases resolve none p <;> simp

theorem grants (fs : List Field) (p : Spelling) (t : Bool) (m : String → Bool) :
    status fs p t m = grant ↔ eligible fs p (fun h _ => t && m h) = true := by
  unfold status eligible
  cases t <;> cases scan .missing fs <;> cases resolve none p <;> simp

theorem forbiddenIff (fs : List Field) (p : Spelling) (t : Bool) (m : String → Bool) :
    status fs p t m = forbidden ↔ t = false ∧
      (∃ h, hosts fs = [some h]) ∧ (∃ n, resolve none p = some n) := by
  simp only [← acceptsExactlyOne]
  unfold status
  cases t <;> cases scan .missing fs <;> cases resolve none p <;> simp <;> split <;> simp

example : early [] (some [8,0]) false (fun _ => true) = forbidden ∧
    status [] (some [8,0]) false (fun _ => true) = bad := by decide

#print axioms sameGrant
#print axioms grants
#print axioms forbiddenIff
end Port
