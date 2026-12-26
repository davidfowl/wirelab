import Std

namespace Retire

-- #257. Each list contains the handler entries on one admitted connection
-- followed by one normal retirement. Assume the worker records every entry
-- and reaches that retirement. Count release_kept calls, not reclaimed bytes.
structure Entry where
  buffered : Bool
  limit : Nat
  body : Nat
  charged : Nat

def full (e : Entry) : Bool :=
  e.buffered && e.limit > 0 && e.body == e.limit

def latch (seen : Bool) (e : Entry) := seen || full e

def calls (entries : List Entry) : Nat :=
  (entries.foldl latch false).toNat

theorem scan (entries : List Entry) (seen : Bool) :
    entries.foldl latch seen = (seen || entries.any full) := by
  induction entries generalizing seen with
  | nil => simp
  | cons e rest ih => simp [ih, latch, Bool.or_assoc]

-- A later short request cannot erase the first qualifying entry.
theorem once (entries : List Entry) :
    calls entries = 1 ↔ ∃ e ∈ entries, full e = true := by
  rw [← List.any_eq_true]
  cases h : entries.any full <;> simp [calls, scan, h]

-- Reset at each new connection, including one with no handler entries.
theorem total (connections : List (List Entry)) :
    (connections.map calls).sum = connections.countP (fun xs => xs.any full) := by
  induction connections with
  | nil => rfl
  | cons xs rest ih =>
    rw [List.map_cons, List.sum_cons, ih, List.countP_cons]
    cases h : xs.any full <;> simp [calls, scan, h, Nat.add_comm]

def upload : Entry := ⟨true, 4194304, 4194304, 4194304⟩
def marker : Entry := ⟨true, 4194304, 0, 0⟩

theorem perRequest :
    let xs := [upload, upload]
    xs.countP full = 2 ∧ calls xs = 1 := by decide

theorem lastOnly :
    let xs := [upload, marker]
    xs.foldl (fun _ e => full e) false = false ∧ calls xs = 1 := by decide

theorem stale :
    let next := [marker]
    next.foldl latch ([upload].foldl latch false) = true ∧ calls next = 0 := by decide

-- A one-byte chunked upload can reserve the whole body limit.
theorem admissionOnly :
    let tiny := { upload with body := 1 }
    tiny.charged = tiny.limit ∧ calls [tiny] = 0 ∧ calls [upload] = 1 := by decide

#print axioms once
#print axioms total
end Retire
