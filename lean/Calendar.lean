namespace Calendar

def jan1 (year : Nat) : Nat :=
  let n := year - 1
  n * 365 + n / 4 - n / 100 + n / 400

abbrev leap (y : Nat) : Prop :=
  y % 4 = 0 ∧ (y % 100 ≠ 0 ∨ y % 400 = 0)

theorem yearLength (y : Nat) (hy : 1 ≤ y) :
    jan1 (y+1) = jan1 y + 365 + (if leap y then 1 else 0) := by
  dsimp only [jan1, leap]
  have a : y / 4 = (y-1) / 4 + (if y % 4 = 0 then 1 else 0) := by split <;> omega
  have b : y / 100 = (y-1) / 100 + (if y % 100 = 0 then 1 else 0) := by split <;> omega
  have c : y / 400 = (y-1) / 400 + (if y % 400 = 0 then 1 else 0) := by split <;> omega
  rw [Nat.add_sub_cancel,a,b,c]
  have ab : y % 100 = 0 → y % 4 = 0 := by omega
  have bc : y % 400 = 0 → y % 100 = 0 := by omega
  have enough : (y-1)/100 ≤ (y-1)*365 := by omega
  generalize (y-1)/100 = n at *
  generalize (y-1)/4 = k at *
  generalize (y-1)/400 = j at *
  by_cases q : y % 400 = 0
  · simp [q,bc q,ab (bc q)]; omega
  by_cases r : y % 100 = 0
  · simp [q,r,ab r]; omega
  by_cases t : y % 4 = 0 <;> simp [q,r,t] <;> omega

def search (day : Nat) : Nat → Nat → Nat → Nat
  | 0, lo, _ => lo
  | fuel+1, lo, hi =>
    if hi ≤ lo + 1 then lo else
    let mid := (lo + hi) / 2
    if jan1 mid ≤ day then search day fuel mid hi
    else search day fuel lo mid

def brackets (day y : Nat) := jan1 y ≤ day ∧ day < jan1 (y+1)

theorem locate (day fuel lo hi : Nat) (order : lo < hi)
    (span : hi - lo ≤ 2^fuel) (lower : jan1 lo ≤ day) (upper : day < jan1 hi) :
    let y := search day fuel lo hi
    lo ≤ y ∧ y < hi ∧ brackets day y := by
  induction fuel generalizing lo hi with
  | zero =>
    have eq : hi = lo + 1 := by simp at span; omega
    subst hi
    exact ⟨Nat.le_refl _, Nat.lt_succ_self _, lower, upper⟩
  | succ fuel ih =>
    rw [Nat.pow_succ] at span
    simp only [search]
    split
    · have eq : hi = lo + 1 := by omega
      subst hi
      exact ⟨Nat.le_refl _, Nat.lt_succ_self _, lower, upper⟩
    · split
      next h =>
        obtain ⟨a,b,c⟩ := ih ((lo+hi)/2) hi (by omega) (by omega) h upper
        exact ⟨by omega,b,c⟩
      next h =>
        obtain ⟨a,b,c⟩ := ih lo ((lo+hi)/2) (by omega) (by omega) lower (by omega)
        exact ⟨a,by omega,c⟩

theorem supported (days : Nat) (limit : days < 2932897) :
    let d := jan1 1970 + days
    let y := search d 13 1970 10000
    1970 ≤ y ∧ y < 10000 ∧ brackets d y := by
  apply locate
  · decide
  · decide
  · omega
  · change 719162 + days < 3652059
    omega

theorem clock (t : Nat) :
    t = t / 86400 * 86400 + (t / 3600 % 24) * 3600 +
        (t / 60 % 60) * 60 + t % 60 := by omega

def months (y : Nat) : List Nat :=
  [31, if leap y then 29 else 28, 31,30,31,30,31,31,30,31,30,31]

theorem cover (y : Nat) (pos : 1 ≤ y) :
    jan1 y + (months y).sum = jan1 (y+1) := by
  rw [yearLength y pos]
  unfold months
  split <;> simp <;> omega

def monthDay : List Nat → Nat → Option (Nat × Nat)
  | [], _ => none
  | len :: rest, d =>
    if d < len then some (0,d+1)
    else (monthDay rest (d-len)).map (fun p => (p.1+1, p.2))

theorem inverse (prior later : List Nat) (len d : Nat) (ok : d < len) :
    monthDay (prior ++ len :: later) (prior.sum + d) =
      some (prior.length, d+1) := by
  induction prior with
  | nil => simp [monthDay, ok]
  | cons n ns ih =>
    simp only [List.cons_append, List.sum_cons, List.length_cons, monthDay]
    rw [if_neg (by omega), show n + ns.sum + d - n = ns.sum + d by omega, ih]
    rfl

theorem total (ls : List Nat) (d : Nat) (ok : d < ls.sum)
    (bound : ∀ n ∈ ls, n ≤ 31) :
    ∃ m v, monthDay ls d = some (m,v) ∧ m < ls.length ∧ 1 ≤ v ∧ v ≤ 31 := by
  induction ls generalizing d with
  | nil => simp at ok
  | cons n ns ih =>
    simp only [List.sum_cons] at ok
    have hn := bound n (by simp)
    by_cases h : d < n
    · exact ⟨0,d+1,by simp [monthDay,h],by simp,by omega,by omega⟩
    obtain ⟨m,v,a,b,c,e⟩ := ih (d-n) (by omega) (fun x hx => bound x (by simp [hx]))
    exact ⟨m+1,v,by simp [monthDay,h,a],by simpa using b,c,e⟩

theorem valid (days : Nat) (limit : days < 2932897) :
    let d := jan1 1970 + days
    let y := search d 13 1970 10000
    ∃ m v, monthDay (months y) (d - jan1 y) = some (m,v) ∧
      m < 12 ∧ 1 ≤ v ∧ v ≤ 31 := by
  obtain ⟨a,_,lo,hi⟩ := supported days limit
  apply total
  · have eq := cover _ (Nat.le_trans (by decide : 1 ≤ 1970) a)
    omega
  · intro n h
    unfold months at h
    split at h <;> simp at h <;> omega

#print axioms inverse
#print axioms valid
#print axioms yearLength
#print axioms supported
#print axioms clock
end Calendar
