import Std

namespace Forward
abbrev Bytes := List UInt8

-- Inputs are an origin path (including any query) or a literal asterisk.
-- The four codes correspond to the cases of the native outbound contract.
def form (proxy star options : Bool) : Nat :=
  match star, options, proxy with
  | true, false, _ => 0
  | _, _, false => 1
  | false, _, true => 2
  | true, true, true => 3

def scheme : Bytes := [104,116,116,112,58,47,47]
def absolute (host : Bytes) (resource : Option Bytes) : Bytes :=
  scheme ++ host ++ resource.getD []

-- The receiver sees the bytes after "http://". It recognizes raw delimiters
-- before any percent decoding. No knowledge of the length of the host.
def split : Bytes → Bytes × Bytes
  | [] => ([], [])
  | c :: cs =>
    if c = 47 ∨ c = 63 then ([], c :: cs) else
      let (name, rest) := split cs
      (c :: name, rest)

def Clean (host : Bytes) : Prop := ∀ c ∈ host, c ≠ 47 ∧ c ≠ 63
def Resource (path : Option Bytes) : Prop :=
  path = none ∨ ∃ tail, path = some (47 :: tail)

def recover (target : Bytes) : Bytes × Option Bytes :=
  let (host, rest) := split (target.drop 7)
  (host, if rest.isEmpty then none else some rest)

theorem boundary (host rest : Bytes) (clean : Clean host)
    (start : rest = [] ∨ ∃ tail, rest = 47 :: tail) :
    split (host ++ rest) = (host, rest) := by
  induction host with
  | nil =>
    rcases start with h | ⟨tail,h⟩ <;> simp [h, split]
  | cons c cs ih =>
    have h := clean c (by simp)
    have t : Clean cs := fun b hb => clean b (by simp [hb])
    rw [List.cons_append, split, if_neg (not_or_intro h.1 h.2), ih t]

theorem roundtrip (host : Bytes) (path : Option Bytes) (clean : Clean host)
    (valid : Resource path) :
    recover (absolute host path) = (host, path) := by
  have strip : (absolute host path).drop 7 = host ++ path.getD [] := by
    rw [absolute, List.append_assoc]
    rfl
  have start : path.getD [] = [] ∨ ∃ tail, path.getD [] = 47 :: tail := by
    rcases valid with h | ⟨tail,h⟩
    · exact Or.inl (by simp [h])
    · exact Or.inr ⟨tail, by simp [h]⟩
  unfold recover
  rw [strip, boundary host _ clean start]
  rcases valid with h | ⟨tail,h⟩ <;> simp [h]

-- Agreement is stronger than merely emitting a valid Host field.
theorem agreement (origin advertised : Bytes) (path : Option Bytes)
    (clean : Clean origin) (valid : Resource path) :
    (recover (absolute origin path)).1 = advertised ↔ origin = advertised := by
  rw [roundtrip _ _ clean valid]

theorem distinct (host : Bytes) (clean : Clean host) :
    recover (absolute host none) ≠ recover (absolute host (some [47])) := by
  rw [roundtrip _ _ clean (Or.inl rfl), roundtrip _ _ clean (Or.inr ⟨[],rfl⟩)]
  simp

-- A client-side writer for the native plan codes. Reject any unknown code.
def render (code : Nat) (peer host raw : Bytes) : Option (Bytes × Bytes) :=
  match code with
  | 1 => some (raw, peer)
  | 2 => some (absolute host (some raw), host)
  | 3 => some (absolute host none, host)
  | _ => none

-- A last proxy must be able to recover the right resource and Host from
-- the selected target. The unproxied case preserves the connection peer.
theorem route (proxy star options : Bool) (peer host raw : Bytes)
    (valid : if star then raw = [42] else ∃ tail, raw = 47 :: tail)
    (clean : Clean host) :
    let sent := render (form proxy star options) peer host raw
    if star && !options then sent = none
    else if proxy then
      ∃ uri, sent = some (uri, host) ∧
        recover uri = (host, if star then none else some raw)
    else sent = some (raw, peer) := by
  have empty := roundtrip host none clean (Or.inl rfl)
  cases star
  · have path := roundtrip host (some raw) clean
      (Or.inr (by simpa using valid))
    cases proxy <;> cases options <;> simp [form, render, path]
  · cases proxy <;> cases options <;> simp [form, render, empty]

#print axioms route
#print axioms boundary
#print axioms roundtrip
#print axioms agreement
#print axioms distinct
end Forward
