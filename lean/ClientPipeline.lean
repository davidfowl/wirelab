import Outstanding

namespace ClientPipeline

-- After a complete final, classify the remaining obligations from the
-- client perspective. Only the last reply can return ownership to idle.
inductive Next where
  | retire | idle | advance | short
  deriving DecidableEq, Repr

def action (closing more buffered : Bool) : Next :=
  match closing, more, buffered with
  | true, true, _ => .short
  | false, true, _ => .advance
  | false, false, false => .idle
  | _, _, _ => .retire

def code : Next → Nat
  | .retire => 0
  | .idle => 1
  | .advance => 2
  | .short => 3

theorem owner (closing buffered : Bool) (rest : List α) :
    action closing (!rest.isEmpty) buffered = .advance ↔
      closing = false ∧ rest ≠ [] := by
  cases rest <;> cases closing <;> cases buffered <;> simp [action]

theorem idle (closing buffered : Bool) (rest : List α) :
    action closing (!rest.isEmpty) buffered = .idle ↔
      closing = false ∧ rest = [] ∧ buffered = false := by
  cases rest <;> cases closing <;> cases buffered <;> simp [action]

-- A closing final discharges exactly its own method. No later response
-- can satisfy an unanswered method, even if already in the receive buffer.
theorem closingPrefix (queue : List α) (before after : List Outstanding.Event)
    (live : (Outstanding.run queue before).stopped = false)
    (head : α) (rest : List α)
    (pending : (Outstanding.run queue before).unanswered = head :: rest) :
    Outstanding.run queue (before ++ .peerClose :: after) =
      ⟨(Outstanding.run queue before).delivered ++ [head], rest, true⟩ := by
  rw [Outstanding.split]
  simp [Outstanding.resume, live, pending, Outstanding.run]

theorem interim (head : α) (rest : List α) (events : List Outstanding.Event) :
    Outstanding.run (head :: rest) (.info :: events) =
      Outstanding.run (head :: rest) events := by rfl

#print axioms owner
#print axioms idle
#print axioms closingPrefix
#print axioms interim
end ClientPipeline
