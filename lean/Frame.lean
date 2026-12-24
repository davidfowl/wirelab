import Std

namespace Frame

inductive State where
  | head (pos : Nat) (first host : Bool) (len : Option Nat) (cr : Bool) (rev : List Char)
  | body (pos remaining : Nat)
  | done (pos : Nat)
  | reject (pos : Nat)
  deriving Repr

def initial := State.head 0 true false none false []

def lengthValue (s : String) : Option Nat := do
  guard (!s.isEmpty)
  s.toList.foldlM (fun n c => do
    guard c.isDigit
    let v := n * 10 + (c.toNat - 48)
    guard (v ≤ 1048576)
    return v) 0

def request (s : String) : Bool :=
  match s.splitOn " " with
  | [m, p, v] => (m == "GET" || m == "POST") && v == "HTTP/1.1" &&
    p.startsWith "/" && p.toList.all (fun c => c.isAlphanum || "/-._~".toList.contains c)
  | _ => false

def line (e : Nat) (first host : Bool) (len : Option Nat) (s : String) : State :=
  if first then
    if request s then .head e false false none false [] else .reject e
  else if s.isEmpty then
    if !host then .reject e else
    match len.getD 0 with
    | 0 => .done e
    | n+1 => .body e (n+1)
  else if !host && s.toLower == "host: localhost" then .head e false true len false []
  else if len.isNone && s.toLower.startsWith "content-length: " then
    match lengthValue (s.drop 16) with
    | some n => .head e false host (some n) false []
    | none => .reject e
  else .reject e

def step (q : State) (b : UInt8) : State :=
  match q with
  | .head p first host len cr rev =>
    let e := p+1
    if e > 8192 then .reject e
    else if cr then
      if b == 10 then line e first host len (String.mk rev.reverse) else .reject e
    else if b == 13 then .head e first host len true rev
    else if b < 32 || b > 126 then .reject e
    else .head e first host len false (Char.ofNat b.toNat :: rev)
  | .body p n => if n ≤ 1 then .done (p+1) else .body (p+1) (n-1)
  | _ => q

def feed (q : State) (xs : List UInt8) := xs.foldl step q

theorem split (q : State) (a b : List UInt8) :
    feed q (a ++ b) = feed (feed q a) b := List.foldl_append

@[simp] theorem stableDone (p : Nat) (xs : List UInt8) :
    feed (.done p) xs = .done p := by
  induction xs with
  | nil => rfl
  | cons x xs ih => exact ih

@[simp] theorem stableReject (p : Nat) (xs : List UInt8) :
    feed (.reject p) xs = .reject p := by
  induction xs with
  | nil => rfl
  | cons x xs ih => exact ih

theorem exactBody (xs : List UInt8) (p n : Nat) :
    feed (.body p (n+1)) xs =
    if xs.length ≤ n then .body (p + xs.length) (n+1-xs.length)
    else .done (p+n+1) := by
  induction xs generalizing p n with
  | nil => simp [feed]
  | cons x xs ih =>
    change feed (step (.body p (n+1)) x) xs = _
    cases n with
    | zero => simp [step]
    | succ n =>
      simp only [step, Nat.succ_le_succ_iff, Nat.not_succ_le_zero, ↓reduceIte,
        Nat.add_sub_cancel, List.length_cons]
      rw [if_neg (by omega), ih]
      split <;> congr 1 <;> omega

def report : State → String
  | .done p => s!"done {p}"
  | .reject p => s!"reject {p}"
  | .head p .. | .body p _ => s!"incomplete {p}"

end Frame

def main : IO Unit := do
  let stdin ← IO.getStdin
  let mut q := Frame.initial
  repeat
    let chunk ← stdin.read 4096
    if chunk.isEmpty then break
    q := Frame.feed q chunk.data.toList
  IO.println (Frame.report q)
