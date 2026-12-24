import ByteRanges
namespace ByteRanges

abbrev Digits := List (Fin 10)

def significant : Digits → Digits
  | [] => []
  | d::ds => if d.val = 0 then significant ds else d::ds

def normal : Digits → Prop
  | [] => True
  | d::_ => 0 < d.val

theorem strip (xs : Digits) :
    normal (significant xs) ∧ number 0 (significant xs) = number 0 xs := by
  induction xs with
  | nil => exact ⟨trivial, rfl⟩
  | cons x xs ih =>
    rw [significant]
    split
    · simp_all [number]
    · simp only [normal, and_true]
      omega

-- Once two prefixes differ, no equal-length pair of tails can reverse the order.
theorem leading (a b : Nat) (xs ys : Digits) (h : a < b)
    (eq : xs.length = ys.length) : number a xs < number b ys := by
  induction xs generalizing a b ys with
  | nil => cases ys <;> simp_all [number]
  | cons x xs ih =>
    cases ys with
    | nil => simp at eq
    | cons y ys =>
      change number (10*a+x.val) xs < number (10*b+y.val) ys
      exact ih _ _ ys (by omega) (by simpa using eq)

theorem shorter (xs ys : Digits) (ny : normal ys) (h : xs.length < ys.length) :
    number 0 xs < number 0 ys := by
  suffices aux : ∀ (zs : Digits) (b : Nat), 0 < b → xs.length ≤ zs.length →
      number 0 xs < number b zs by
    cases ys with
    | nil => simp at h
    | cons y ys =>
      change number 0 xs < number (10*0+y.val) ys
      apply aux
      · simpa [normal] using ny
      · exact Nat.le_of_lt_succ h
  intro zs
  induction zs with
  | nil =>
    intro b hb hlen
    exact leading _ _ _ _ hb (by simp_all)
  | cons z zs ih =>
    intro b hb hlen
    by_cases eq : xs.length = (z::zs).length
    · exact leading _ _ _ _ hb eq
    · change number 0 xs < number (10*b+z.val) zs
      apply ih
      · omega
      · simp only [List.length_cons] at *
        omega

def lexLess : Digits → Digits → Bool
  | x::xs, y::ys => if x.val == y.val then lexLess xs ys else x.val < y.val
  | _, _ => false

theorem equalLength (xs ys : Digits) (a : Nat) (eq : xs.length = ys.length) :
    lexLess xs ys = true ↔ number a xs < number a ys := by
  induction xs generalizing a ys with
  | nil => cases ys <;> simp_all [lexLess,number]
  | cons x xs ih =>
    cases ys with
    | nil => simp at eq
    | cons y ys =>
      have len : xs.length = ys.length := by simpa using eq
      change lexLess (x::xs) (y::ys) = true ↔ number (10*a+x.val) xs < number (10*a+y.val) ys
      rw [lexLess]
      split
      · rename_i e
        rw [beq_iff_eq.mp e, ih ys _ len]
      · rename_i e
        simp only [beq_iff_eq] at e
        simp only [decide_eq_true_eq]
        constructor
        · intro h
          exact leading _ _ _ _ (by omega) len
        · intro h
          apply Classical.byContradiction
          intro hn
          exact Nat.lt_asymm h (leading _ _ _ _ (by omega) len.symm)

def reversed (first last : Digits) :=
  let x := significant last
  let y := significant first
  if x.length == y.length then lexLess x y else decide (x.length < y.length)

theorem reversedExact (first last : Digits) :
    reversed first last = true ↔ number 0 last < number 0 first := by
  obtain ⟨nf,hf⟩ := strip first
  obtain ⟨nl,hl⟩ := strip last
  rw [← hl, ← hf]
  unfold reversed
  dsimp only
  split
  · exact equalLength _ _ _ (by apply beq_iff_eq.mp; assumption)
  · rename_i h
    simp only [beq_iff_eq] at h
    simp only [decide_eq_true_eq]
    constructor
    · exact shorter _ _ nf
    · intro lt
      apply Classical.byContradiction
      intro hn
      exact Nat.lt_asymm lt (shorter _ _ nl (by omega))

theorem ninetyNine : reversed [9,9] [9,8] = true := by decide
#print axioms ninetyNine
#print axioms reversedExact
end ByteRanges
