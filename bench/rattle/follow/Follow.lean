import Std

namespace Follow

-- A successful visit on the first borrowed attempt earns one extra
-- call. The follow-up never earns another, regardless of success.
def next (follow took : Bool) : Bool := !follow && took

theorem consumed (took : Bool) : next true took = false := by
  rfl

theorem two (a b : Bool) :
    next false a = false ∨ next (next false a) b = false := by
  cases a <;> simp [next]

-- A turn begins after observing the neighbor without home readiness.
-- Classify by whether the first and the extra checks take a guest.
structure Turn where
  first : Bool
  second : Bool
  owed : second → first

def calls (t : Turn) : Nat := 2 + (next false t.first).toNat

def missed (t : Turn) : Nat := if t.first && !t.second then 1 else 0

def hits (t : Turn) : Nat := t.second.toNat

-- To cover the same successful second visits by fresh dual polls
-- would cost two calls each. Each empty second attempt costs one.
theorem per_turn (t : Turn) :
    calls t + hits t = 2 + 2 * hits t + missed t := by
  rcases t with ⟨a,b,h⟩
  cases a <;> cases b <;> simp [calls, hits, missed, next]
  exact Bool.false_ne_true (h rfl)

theorem sum (ts : List Turn) :
    (ts.map calls).sum + (ts.map hits).sum =
      2 * ts.length + 2 * (ts.map hits).sum + (ts.map missed).sum := by
  induction ts with
  | nil => simp
  | cons t ts ih =>
    have one := per_turn t
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    omega

end Follow
