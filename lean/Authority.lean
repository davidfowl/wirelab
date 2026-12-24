import Std
namespace Authority
-- The input is a list of field occurrences before combining duplicates.
-- An invalid Host is an occurrence, never an absent field.
inductive Field where
  | host (value : Option String)
  | other

inductive Seen where
  | missing
  | one (value : String)
  | rejected
  deriving DecidableEq

def step : Seen → Field → Seen
  | q, .other => q
  | .missing, .host (some value) => .one value
  | _, .host _ => .rejected

def scan (q : Seen) (fields : List Field) := fields.foldl step q

-- Declarative specification retains every occurrence. No last-value wins.
def hosts (fields : List Field) : List (Option String) :=
  fields.filterMap (fun f => match f with
    | .host value => some value
    | .other => none)

def classify : List (Option String) → Seen
  | [] => .missing
  | [some value] => .one value
  | _ => .rejected

theorem appendOne (seen : List (Option String)) (f : Field) :
    step (classify seen) f = classify (seen ++ hosts [f]) := by
  cases f with
  | other => simp [hosts,step]
  | host value =>
    cases seen with
    | nil => cases value <;> rfl
    | cons a tail => cases tail <;> cases a <;> rfl

theorem refine (seen : List (Option String)) (fields : List Field) :
    scan (classify seen) fields = classify (seen ++ hosts fields) := by
  induction fields generalizing seen with
  | nil => simp [hosts,scan]
  | cons f fs ih =>
    change scan (step (classify seen) f) fs = _
    rw [appendOne,ih,List.append_assoc]
    cases f <;> simp [hosts]

theorem scanSpec (fields : List Field) :
    scan .missing fields = classify (hosts fields) := by
  simpa using refine [] fields

theorem segment (q : Seen) (a b : List Field) :
    scan q (a ++ b) = scan (scan q a) b := List.foldl_append

theorem acceptsExactlyOne (fields : List Field) (v : String) :
    scan .missing fields = .one v ↔ hosts fields = [some v] := by
  rw [scanSpec]
  cases hosts fields with
  | nil => simp [classify]
  | cons a rest => cases rest <;> cases a <;> simp [classify]

inductive Method where
  | connect | options | other
  deriving DecidableEq
inductive Target where
  | origin
  | absolute (authority : String)
  | authority (name : String) (port : String)
  | star

def select (m : Method) (t : Target) (fields : List Field) : Option String :=
  match scan .missing fields with
  | .one h =>
    match m,t with
    | .connect,.authority name port => some (name ++ ":" ++ port)
    | .connect,_ => none
    | .options,.star => some h
    | _,.absolute a => some a
    | _,.origin => some h
    | _,_ => none
  | _ => none

theorem requiresHost (m : Method) (t : Target) (fs : List Field) (route : String)
    (ok : select m t fs = some route) : ∃ h, hosts fs = [some h] := by
  cases e : scan .missing fs with
  | one h => exact ⟨h,(acceptsExactlyOne fs h).mp e⟩
  | missing | rejected => simp [select,e] at ok

theorem absoluteWins (m : Method) (a h : String) (fs : List Field)
    (ordinary : m ≠ .connect) (valid : hosts fs = [some h]) :
    select m (.absolute a) fs = some a := by
  have eq := (acceptsExactlyOne fs h).mpr valid
  cases m <;> simp_all [select]

theorem starIff (m : Method) (fs : List Field) (h : String)
    (valid : hosts fs = [some h]) :
    select m .star fs = some h ↔ m = .options := by
  have eq := (acceptsExactlyOne fs h).mpr valid
  cases m <;> simp [select,eq]

theorem connectOnly (m : Method) (fs : List Field) (h name : String) (port : String)
    (valid : hosts fs = [some h]) :
    select m (.authority name port) fs = some (name ++ ":" ++ port) ↔ m = .connect := by
  have eq := (acceptsExactlyOne fs h).mpr valid
  cases m <;> simp [select,eq]
end Authority

#print axioms Authority.acceptsExactlyOne
#print axioms Authority.absoluteWins

namespace Authority
-- RFC 9110 §§4.2.3 and 4.3.1. Input is already parsed and validated.
-- Restricted to ASCII names without percent escapes. Keep terminal dots.
inductive Scheme where
  | http | https
  deriving DecidableEq
def defaultPort : Scheme → Nat
  | .http => 80
  | .https => 443

def foldASCII (n : Nat) := if 65 ≤ n ∧ n ≤ 90 then n + 32 else n

theorem foldTwice (n : Nat) : foldASCII (foldASCII n) = foldASCII n := by
  unfold foldASCII
  repeat' first | omega | split

structure Key where
  scheme : Scheme
  host : List Nat
  port : Nat
  deriving DecidableEq

def key (s : Scheme) (host : List Nat) (port : Option Nat) : Key :=
  ⟨s,host.map foldASCII,port.getD (defaultPort s)⟩

theorem stable (s : Scheme) (host : List Nat) (p : Option Nat) :
    key s (host.map foldASCII) p = key s host p := by
  simp [key,List.map_map,Function.comp_def,foldTwice]

theorem letterCase (s : Scheme) (before after : List Nat) (c : Nat)
    (upper : 65 ≤ c ∧ c ≤ 90) (p : Option Nat) :
    key s (before ++ c :: after) p = key s (before ++ (c+32) :: after) p := by
  have h : foldASCII c = foldASCII (c+32) := by
    unfold foldASCII
    repeat' first | omega | split
  simp [key,h]

theorem defaultEquivalent (s : Scheme) (host : List Nat) :
    key s host none = key s host (some (defaultPort s)) := rfl

theorem portIsolation (s t : Scheme) (a b : List Nat) (p q : Nat) (different : p ≠ q) :
    key s a (some p) ≠ key t b (some q) := by simp [key,different]

theorem schemeIsolation (a b : List Nat) (p q : Option Nat) :
    key .http a p ≠ key .https b q := by simp [key]
end Authority
#print axioms Authority.letterCase
#print axioms Authority.portIsolation

namespace Authority

-- Replace the validated field at its original position. Never create a
-- missing occurrence or collapse duplicates during projection.
def project (a : String) : Field → Field
  | .other => .other
  | .host none => .host none
  | .host (some _) => .host (some a)

theorem projectedHosts (a : String) (fs : List Field) :
    hosts (fs.map (project a)) = (hosts fs).map (Option.map (fun _ => a)) := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    cases f with
    | other => exact ih
    | host v =>
      cases v <;> simp [hosts, project] at ih ⊢ <;> exact ih

theorem singleView (a h : String) (fs : List Field) (ok : hosts fs = [some h]) :
    select .other (.absolute a) fs =
    select .other .origin (fs.map (project a)) ∧
    hosts (fs.map (project a)) = [some a] := by
  have one : hosts (fs.map (project a)) = [some a] := by
    rw [projectedHosts,ok]
    rfl
  refine ⟨?_, one⟩
  rw [absoluteWins .other a h fs (by decide) ok]
  simp [select,(acceptsExactlyOne _ a).mpr one]

theorem projectionPreservesValidity (a : String) (fs : List Field) :
    (∃ h, hosts (fs.map (project a)) = [some h]) ↔ (∃ h, hosts fs = [some h]) := by
  rw [projectedHosts]
  cases hosts fs with
  | nil => simp
  | cons v tail => cases tail <;> cases v <;> simp

end Authority
#print axioms Authority.singleView
#print axioms Authority.projectionPreservesValidity
