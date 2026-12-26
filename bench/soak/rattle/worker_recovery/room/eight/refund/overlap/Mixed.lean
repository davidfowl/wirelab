import Std

namespace Mixed

-- One worker in ../refund.patch, from one settled counter read to the next.
-- Assume no counter wrap, one refund per collected body, and only the two
-- measured (body.len(), body.capacity()) pairs from the capped collector.
-- The slots counter sums vector capacities, not admission charges. A tiny
-- chunked request still reserves the same 4 MiB as a full one.
structure Body where
  tiny : Bool
  last : Bool  -- Reservation::drop observed previous + bytes == capacity

def limit : Nat := 4194304

def tinyCount (xs : List Body) := xs.countP (·.tiny)
def finals (tiny : Bool) (xs : List Body) :=
  xs.countP (fun x => x.last && x.tiny == tiny)

def totals : List Body → Nat × Nat
  | [] => (0, 0)
  | x :: xs =>
    let (bytes, slots) := totals xs
    if x.tiny then (bytes + 1, slots + 8) else (bytes + limit, slots + limit)

def bytes (n t : Nat) := limit * (n - t) + t
def slots (n t : Nat) := limit * (n - t) + 8 * t

-- No requirement that a particular worker restores credit. In trim mode
-- only full final refunds call release_kept. Nothing here implies that
-- the call reclaimed memory or that a given order of refunds occurred.
theorem ledger (xs : List Body) :
    tinyCount xs ≤ xs.length ∧
    (totals xs).1 = bytes xs.length (tinyCount xs) ∧
    (totals xs).2 = slots xs.length (tinyCount xs) ∧
    finals false xs ≤ xs.length - tinyCount xs ∧
    finals true xs ≤ tinyCount xs := by
  unfold bytes slots limit finals tinyCount
  induction xs with
  | nil => decide
  | cons x xs ih =>
    obtain ⟨tiny, last⟩ := x
    cases tiny <;> cases last <;>
      simp [List.countP_cons, totals, limit] at ih ⊢ <;> omega

-- Once n and bytes are known, the second counter is an independent check.
theorem unique (n t u : Nat) (ht : t ≤ n) (hu : u ≤ n) (same : bytes n t = bytes n u) :
    t = u := by
  unfold bytes limit at same
  omega

def reconstruct (n b : Nat) := n - (b - n) / (limit - 1)

theorem recover (n t : Nat) (ht : t ≤ n) : reconstruct n (bytes n t) = t := by
  have extra : bytes n t - n = (limit - 1) * (n - t) := by
    unfold bytes limit
    omega
  unfold reconstruct
  rw [extra, Nat.mul_div_cancel_left _ (by decide : 0 < limit - 1)]
  omega

def decode (n b c : Nat) : Option (Nat × Nat) :=
  let t := reconstruct n b
  if b = bytes n t ∧ c = slots n t then some (n - t, t) else none

theorem checked (n b c t : Nat) :
    decode n b c = some (n - t, t) ↔ t ≤ n ∧ b = bytes n t ∧ c = slots n t := by
  constructor
  · intro h
    simp only [decode] at h
    split at h
    · obtain ⟨_, rfl⟩ := Prod.mk.inj (Option.some.inj h)
      exact ⟨Nat.sub_le _ _, by assumption⟩
    · contradiction
  · rintro ⟨ht, rfl, rfl⟩
    simp [decode, recover n t ht]

-- The executable reconstruction and both bounds apply to the same worker.
theorem worker (xs : List Body) :
    ∃ full tiny, decode xs.length (totals xs).1 (totals xs).2 = some (full, tiny) ∧
      finals false xs ≤ full ∧ finals true xs ≤ tiny := by
  obtain ⟨ht, hb, hc, hf, hs⟩ := ledger xs
  exact ⟨xs.length - tinyCount xs, tinyCount xs, (checked _ _ _ _).mpr ⟨ht, hb, hc⟩, hf, hs⟩

end Mixed

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [n, bytes, capacity] := (arg.splitOn ",").mapM String.toNat?
      | do
        IO.println "invalid"
        continue
    match Mixed.decode n bytes capacity with
    | some (full, tiny) => IO.println s!"{full} {tiny}"
    | none => IO.println "invalid"
