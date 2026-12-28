import Std

namespace DateCache

-- Model only the key and value, leaving the calendar formatter opaque.
-- A missing sample is the pre-epoch error. A present sample can fail
-- formatting (e.g. year 10000). Neither failure mutates the cache.
abbrev Entry := Option (Nat × String)

def valid (imf : Nat → Option String) : Entry → Prop
  | none => True
  | some (key, text) => imf key = some text

def render (imf : Nat → Option String) (cache : Entry) (now : Nat) :
    Option String × Entry :=
  match cache with
  | some (old, text) =>
    if old = now then (some text, cache)
    else match imf now with
      | none => (none, cache)
      | some fresh => (some fresh, some (now, fresh))
  | none =>
    match imf now with
    | none => (none, cache)
    | some fresh => (some fresh, some (now, fresh))

theorem one (imf : Nat → Option String) (cache : Entry) (now : Nat)
    (h : valid imf cache) :
    (render imf cache now).1 = imf now ∧ valid imf (render imf cache now).2 := by
  cases cache with
  | none =>
    cases e : imf now <;> simp [render, valid, e]
  | some pair =>
    rcases pair with ⟨old, text⟩
    by_cases eq : old = now
    · subst old
      simp [valid] at h
      simp [render, valid, h]
    · cases e : imf now <;> simp_all [render, valid]

def run (imf : Nat → Option String) : Entry → List (Option Nat) → List (Option String)
  | _, [] => []
  | c, none :: rest => none :: run imf c rest
  | c, some n :: rest => (render imf c n).1 :: run imf (render imf c n).2 rest

theorem history (imf : Nat → Option String) (c : Entry) (samples : List (Option Nat))
    (h : valid imf c) : run imf c samples = samples.map (fun s => s.bind imf) := by
  induction samples generalizing c with
  | nil => rfl
  | cons sample rest ih =>
    cases sample with
    | none => simp [run, ih c h]
    | some n =>
      have ok := one imf c n h
      simp [run, ok.1, ih _ ok.2]

end DateCache
