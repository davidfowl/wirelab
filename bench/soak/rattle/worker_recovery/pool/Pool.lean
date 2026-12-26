import Std

namespace BodyPool

-- #257. Project one listener onto requests charged a full grant. A slot
-- stands for one maximum body. Waiting and writing both consume credit.
-- Each reading vector fits its grant. Idle entries record logical lengths,
-- so clearing a vector means length zero, with no claim about its bytes.
structure State where
  waiting : Nat
  reading : Nat
  writing : Nat
  idle : List Nat

def empty : State := ⟨0, 0, 0, []⟩
def charged (s : State) := s.waiting + s.reading + s.writing

-- The callback has finished borrowing the body. Only a complete, full
-- upload with exact capacity may be cached. A rejected vector is dropped.
def park (size used capacity : Nat) (pool : List Nat) : List Nat :=
  if used = size ∧ capacity = size ∧ pool.length < 2 then 0 :: pool else pool

-- Linearize each pop and push under the listener's lock. Partial reads
-- after the first positive slice do not affect ownership. Early failure
-- drops any active vector and still holds the reservation through output.
inductive Step (slots size : Nat) : State → State → Prop
  | reserve (s) (free : charged s < slots) :
      Step slots size s { s with waiting := s.waiting + 1 }
  | first (s : State) (pending : 0 < s.waiting) :
      Step slots size s { s with
        waiting := s.waiting - 1, reading := s.reading + 1, idle := s.idle.tail }
  | callback (s : State) (active : 0 < s.reading) (used capacity : Nat) :
      Step slots size s { s with
        reading := s.reading - 1, writing := s.writing + 1, idle := park size used capacity s.idle }
  | noPayload (s : State) (pending : 0 < s.waiting) :
      Step slots size s { s with waiting := s.waiting - 1, writing := s.writing + 1 }
  | dropBody (s : State) (active : 0 < s.reading) :
      Step slots size s { s with reading := s.reading - 1, writing := s.writing + 1 }
  | finish (s : State) (pending : 0 < s.writing) :
      Step slots size s { s with writing := s.writing - 1 }

def bounded (slots : Nat) (s : State) : Prop :=
  charged s ≤ slots ∧ s.reading + s.idle.length ≤ slots ∧
  s.idle.length ≤ 2 ∧ ∀ n ∈ s.idle, n = 0

theorem preserve {slots size : Nat} {s t : State} (h : bounded slots s)
    (step : Step slots size s t) : bounded slots t := by
  rcases h with ⟨budget, vectors, cap, cleared⟩
  unfold charged at budget
  cases step with
  | first pending =>
    have tail : ∀ n ∈ s.idle.tail, n = 0 :=
      fun n member => cleared n (List.mem_of_mem_tail member)
    simp only [bounded, charged, List.length_tail]
    exact ⟨by omega, by omega, by omega, tail⟩
  | callback active used capacity =>
    simp only [bounded, charged, park]
    split
    · simp only [List.length_cons, List.forall_mem_cons]
      exact ⟨by omega, by omega, by omega, trivial, cleared⟩
    · exact ⟨by omega, by omega, cap, cleared⟩
  | reserve free =>
    unfold charged at free
    exact ⟨by simp only [charged]; omega, vectors, cap, cleared⟩
  | _ =>
    simp only [bounded, charged]
    exact ⟨by omega, by omega, cap, cleared⟩

inductive Trace (slots size : Nat) : State → Prop
  | start : Trace slots size empty
  | next {s t : State} : Trace slots size s → Step slots size s t → Trace slots size t

-- The bound holds across any finite interleaving of these events.
-- Smaller grants, allocator rounding, temporary copies and RSS are
-- outside the model. It assumes the native code follows these steps.
theorem reachable {slots size : Nat} {s : State}
    (trace : Trace slots size s) : bounded slots s := by
  induction trace with
  | start => simp [bounded, charged, empty]
  | next _ step ih => exact preserve ih step

-- With one admitted body, the vector can already be idle while credit
-- remains charged. Summing credit and idle capacity would double count.
theorem doubleCount : ∃ s, Trace 1 4 s ∧ charged s + s.idle.length > 1 := by
  have granted : Trace 1 4 ⟨1, 0, 0, []⟩ :=
    .next .start (.reserve empty (by decide))
  have reading : Trace 1 4 ⟨0, 1, 0, []⟩ :=
    .next granted (.first _ (by decide))
  have writing : Trace 1 4 ⟨0, 0, 1, [0]⟩ :=
    .next reading (.callback _ (by decide) 4 4)
  exact ⟨_, writing, by decide⟩

-- Dropping the cap would retain a third idle vector after three
-- concurrent requests finish their callbacks before any new checkout.
example : park 4 4 4 [0, 0] = [0, 0] ∧ (0 :: [0, 0]).length > 2 := by decide
example : park 4 3 4 [] = [] ∧ park 4 4 8 [] = [] := by decide

#print axioms reachable
#print axioms doubleCount
end BodyPool
