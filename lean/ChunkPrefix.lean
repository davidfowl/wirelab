import ChunkExt

/-!
RFC 9112 §§7.1–7.1.1. The input is one chunk-size line without CRLF.
We model the C# guard, UInt64 parse and local size cap separately from
the extension scanner. Contract is an assumption about Utf8Parser with
format 'X'. No theorem here verifies the BCL, the JIT or span access.
-/
namespace ChunkPrefix

-- ASCII HEXDIG. The fold uses unbounded arithmetic, including leading zeroes.
def digit (b : Nat) : Nat :=
  if 48 ≤ b ∧ b ≤ 57 then b - 48
  else if 65 ≤ b ∧ b ≤ 70 then b - 65 + 10
  else if 97 ≤ b ∧ b ≤ 102 then b - 97 + 10
  else 16

def hex (b : Nat) : Bool := decide (digit b < 16)
def value (ds : List Nat) := ds.foldl (fun n b => 16 * n + digit b) 0
def startsHex (xs : List Nat) := xs.head?.any hex

-- Independent line requirement. This split does not demand maximality.
def spec (cap : Nat) (xs : List Nat) (n : Nat) : Prop :=
  ∃ ds rest, xs = ds ++ rest ∧ ds ≠ [] ∧ (∀ b ∈ ds, hex b = true) ∧
    value ds = n ∧ n ≤ cap ∧ ChunkExt.grammar (rest.map ChunkExt.classify)

abbrev Parser := List Nat → Option (Nat × Nat)

def reference (xs : List Nat) : Option (Nat × Nat) :=
  let ds := xs.takeWhile hex
  if value ds < 2^64 then some (value ds, ds.length) else none

-- No promise is needed for input rejected by the leading byte guard.
def Contract (parse : Parser) : Prop :=
  ∀ xs, (∀ b ∈ xs, b < 256) → startsHex xs = true → parse xs = reference xs

inductive Result where
  | invalid | tooLarge | ok (size consumed : Nat)
  deriving DecidableEq

def read (parse : Parser) (cap : Nat) (xs : List Nat) : Result :=
  if startsHex xs then
    match parse xs with
    | none => .tooLarge
    | some (n, i) => if n > cap then .tooLarge else .ok n i
  else .invalid

def line (parse : Parser) (cap : Nat) (accepts : List Nat → Bool) (xs : List Nat) (n : Nat) : Prop :=
  ∃ i, read parse cap xs = .ok n i ∧ accepts (xs.drop i) = true

-- The cap fits UInt64. Overflow and an exact result above the cap
-- therefore lead to the same rejection before examining any extension.
theorem decision (parse : Parser) (h : Contract parse) (cap : Nat) (fits : cap < 2^64)
    (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) :
    read parse cap xs =
      if startsHex xs then
        let ds := xs.takeWhile hex
        if value ds ≤ cap then .ok (value ds) ds.length else .tooLarge
      else .invalid := by
  by_cases first : startsHex xs = true
  · rw [read, if_pos first, h xs valid first, if_pos first]
    by_cases small : value (xs.takeWhile hex) ≤ cap
    · simp [reference, small, Nat.lt_of_le_of_lt small fits, Nat.not_lt_of_ge small]
    · by_cases fitsULong : value (xs.takeWhile hex) < 2^64 <;>
        simp [reference, small, fitsULong, Nat.lt_of_not_ge small]
  · simp [read, first]

theorem parsed (parse : Parser) (h : Contract parse) (cap : Nat) (fits : cap < 2^64)
    (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) (n i : Nat) :
    read parse cap xs = .ok n i ↔
      startsHex xs = true ∧ value (xs.takeWhile hex) = n ∧ n ≤ cap ∧
      (xs.takeWhile hex).length = i := by
  rw [decision parse h cap fits xs valid]
  split
  · simp only
    split <;> simp_all <;> omega
  · simp_all

-- An extension cannot start with a hexadecimal digit. Its symbol is tok,
-- whose derivative at the extension boundary accepts no word.
theorem noHex (rest : List Nat) (ok : ChunkExt.grammar (rest.map ChunkExt.classify)) :
    rest.takeWhile hex = [] := by
  cases rest with
  | nil => rfl
  | cons b bs =>
    apply List.takeWhile_cons_of_neg
    intro hb
    have tag : ChunkExt.classify b = .tok := by
      simp only [hex, decide_eq_true_eq, digit] at hb
      unfold ChunkExt.classify
      repeat' first | rfl | omega | split at hb | split
    rw [List.map_cons, tag] at ok
    exact (congrFun (ChunkExt.derivative .boundary .tok) (bs.map ChunkExt.classify)).mp ok

theorem exactLine (parse : Parser) (h : Contract parse) (cap : Nat) (fits : cap < 2^64)
    (accepts : List Nat → Bool)
    (suffix : ∀ ys : List Nat, (∀ b ∈ ys, b < 256) →
      (accepts ys = true ↔ ChunkExt.grammar (ys.map ChunkExt.classify)))
    (xs : List Nat) (valid : ∀ b ∈ xs, b < 256) (n : Nat) :
    line parse cap accepts xs n ↔ spec cap xs n := by
  constructor
  · rintro ⟨i, success, accepted⟩
    obtain ⟨first, size, small, used⟩ := (parsed parse h cap fits xs valid n i).mp success
    have split : xs = xs.takeWhile hex ++ xs.drop i := by
      have eq : xs.takeWhile hex ++ xs.dropWhile hex = xs := List.takeWhile_append_dropWhile
      have rest := congrArg (List.drop i) eq
      rw [List.drop_left' used] at rest
      rw [← rest, eq]
    have nonempty : xs.takeWhile hex ≠ [] := by
      cases xs with
      | nil => contradiction
      | cons b bs =>
        change hex b = true at first
        simp [first]
    exact ⟨_, _, split, nonempty, List.all_eq_true.mp List.all_takeWhile, size, small,
      (suffix _ (fun b hb => valid b (List.mem_of_mem_drop hb))).mp accepted⟩
  · rintro ⟨ds, rest, rfl, nonempty, digits, size, small, ok⟩
    have first : startsHex (ds ++ rest) = true := by
      cases ds with
      | nil => contradiction
      | cons b bs => exact digits b (by simp)
    have maximal : (ds ++ rest).takeWhile hex = ds := by
      rw [List.takeWhile_append_of_pos digits, noHex rest ok, List.append_nil]
    refine ⟨ds.length, (parsed parse h cap fits _ valid _ _).mpr ?_, ?_⟩
    · rw [maximal]
      exact ⟨first, size, small, rfl⟩
    · rw [List.drop_left]
      exact (suffix rest (fun b hb => valid b (by simp [hb]))).mpr ok

-- Concrete cases use the reference parser, not a runtime invocation.
private def ascii (s : String) := s.toList.map Char.toNat

example (p : Parser) : read p 1125899906842624 [] = .invalid := rfl
example (p : Parser) : read p 1125899906842624 (ascii ";x") = .invalid := rfl
example : read reference 1125899906842624 (ascii "000000000aF;x") = .ok 175 11 := by decide
example : read reference 1125899906842624 (ascii "4000000000000 ;x") = .ok 1125899906842624 13 := by decide
example : read reference 1125899906842624 (ascii "4000000000001") = .tooLarge := by decide
example : reference (ascii "FFFFFFFFFFFFFFFF") = some (18446744073709551615, 16) := by decide
example : reference (ascii "10000000000000000") = none := by decide
example : read reference 1125899906842624 (ascii "10000000000000000") = .tooLarge := by decide

#print axioms decision
#print axioms exactLine
end ChunkPrefix
