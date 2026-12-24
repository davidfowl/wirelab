import ClientReuse

namespace ClientBoundary
open Outstanding

-- The input is a prefix of a valid response. head includes all interim
-- heads and the final empty line. framed counts the wire bytes after it,
-- including coding overhead and the complete trailer section.
inductive Mode where
  | persistent | closing | eof
  deriving DecidableEq, Repr

def needed (mode : Mode) (head framed : Nat) : Nat :=
  if mode = .eof then head else head + framed

-- Each transport read discharges some of the remaining obligation.
def remaining (debt : Nat) (reads : List Nat) :=
  reads.foldl (fun left n => left - n) debt

theorem segmented (debt : Nat) (reads : List Nat) :
    remaining debt reads = debt - reads.sum := by
  induction reads generalizing debt with
  | nil => simp [remaining]
  | cons n ns ih =>
    change remaining (debt - n) ns = _
    rw [ih, List.sum_cons, Nat.sub_sub]

-- A clean FIN is supplied for every mode except a complete self-delimited
-- reply. No reset, decode failure, or timeout is a clean FIN.
def classify (mode : Mode) (head framed buffered : Nat) (reads : List Nat) : Event :=
  if remaining (needed mode head framed) reads ≠ 0 then .fault
  else if mode = .persistent ∧ buffered = 0 then .final else .peerClose

def Complete (mode : Mode) (head framed received : Nat) : Prop :=
  head ≤ received ∧ (mode = .eof ∨ head + framed ≤ received)

theorem delivery (m : Mode) (h f extra : Nat) (reads : List Nat) :
    (run [1] [classify m h f extra reads]).delivered = [1] ↔
      Complete m h f reads.sum := by
  unfold classify
  rw [segmented]
  cases m <;> simp [Complete, needed] <;> (repeat' split) <;> simp [run] <;> omega

theorem reuse (m : Mode) (h f extra : Nat) (reads : List Nat) :
    ClientReuse.CanSend 1 [classify m h f extra reads] ↔
      h + f ≤ reads.sum ∧ m = .persistent ∧ extra = 0 := by
  rw [ClientReuse.exactly]
  unfold classify
  rw [segmented]
  cases m <;> simp [needed] <;> (repeat' split) <;> simp [ClientReuse.Allowed] <;> omega

-- After a complete head, every received prefix of a close-delimited
-- payload is indistinguishable from an intentionally shorter payload.
-- The same cut with a longer explicit length must leave a debt.
theorem ambiguous (part suffix : List UInt8) (h : Nat) (more : suffix ≠ []) :
    (part ++ suffix).take part.length = part ∧
    classify .eof h (part ++ suffix).length 0 [h, part.length] = .peerClose ∧
    classify .persistent h (part ++ suffix).length 0 [h, part.length] = .fault := by
  have pos : 0 < suffix.length := List.length_pos_iff.mpr more
  simp [classify, segmented, needed]
  <;> omega

#print axioms segmented
#print axioms delivery
#print axioms reuse
#print axioms ambiguous
end ClientBoundary
