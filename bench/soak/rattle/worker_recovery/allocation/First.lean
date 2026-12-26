import Std

namespace First

-- #257. The grant is the declared size or the chunked decoded limit.
-- Model a fresh vector, successful allocation and no integer overflow.
-- Requested byte slots exclude allocator rounding and resident pages.
structure State where
  body : List UInt8
  pending : Option Nat
  requested : Nat
  calls : Nat
  deriving DecidableEq

def empty (grant : Nat) : State := ⟨[], some grant, 0, 0⟩

def append (s : State) (part : List UInt8) : State :=
  if part = [] then s
  else match s.pending with
    | some grant => ⟨part, none, grant, s.calls + 1⟩
    | none => { s with body := s.body ++ part }

def run (grant : Nat) (parts : List (List UInt8)) :=
  parts.foldl append (empty grant)

-- Reference only the decoded bytes, independent of their segmentation.
def expected (grant : Nat) (bytes : List UInt8) : State :=
  if bytes = [] then empty grant else ⟨bytes, none, grant, 1⟩

theorem fold (grant : Nat) (parts : List (List UInt8)) (before : List UInt8) :
    parts.foldl append (expected grant before) =
      expected grant (before ++ parts.flatten) := by
  induction parts generalizing before with
  | nil => simp
  | cons part rest ih =>
    have next : append (expected grant before) part =
        expected grant (before ++ part) := by
      cases before <;> cases part <;> simp [append, expected, empty]
    rw [List.foldl_cons, next, ih, List.flatten_cons, List.append_assoc]

-- Applies at every prefix, including a wait for the first positive slice.
-- The logical spare slots cannot exceed the unused grant.
theorem bounded (grant : Nat) (parts : List (List UInt8))
    (fits : parts.flatten.length ≤ grant) :
    let s := run grant parts
    s.body = parts.flatten ∧
    s.pending = (if parts.flatten = [] then some grant else none) ∧
    s.calls = (if parts.flatten = [] then 0 else 1) ∧
    s.requested = (if parts.flatten = [] then 0 else grant) ∧
    s.body.length ≤ s.requested ∧
    s.requested - s.body.length ≤ grant - s.body.length := by
  have state : run grant parts = expected grant parts.flatten := by
    simpa [run, expected, empty] using fold grant parts []
  rw [state]
  by_cases h : parts.flatten = [] <;> simp [expected, h, empty]
  simpa using fits

-- Reserving at admission preserves the empty payload but adds a call.
theorem eager :
    let early : State := ⟨[], none, 4194304, 1⟩
    let delayed := run 4194304 [[], []]
    early.body = delayed.body ∧ early.calls ≠ delayed.calls := by decide

#print axioms bounded
#print axioms eager
end First
