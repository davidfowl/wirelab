import Conditions
namespace DateGate

-- The last possible matching year is the current year plus 50, or
-- one less if the month/day/time part lies beyond the anniversary.
def top (year nowSuffix suffix : Nat) :=
  if suffix ≤ nowSuffix then year + 50 else year + 49

def expand (limit yy : Nat) := limit - ((limit - yy) % 100)

theorem window (limit yy : Nat) (high : 100 ≤ limit) (digits : yy < 100) :
    expand limit yy ≤ limit ∧ limit < expand limit yy + 100 ∧
    expand limit yy % 100 = yy := by
  unfold expand
  omega

theorem latest (year nowSuffix suffix yy candidate : Nat) (high : 1900 ≤ year)
    (digits : yy < 100) (same : candidate % 100 = yy)
    (ok : candidate < year + 50 ∨ candidate = year + 50 ∧ suffix ≤ nowSuffix) :
    candidate ≤ expand (top year nowSuffix suffix) yy := by
  have h := window (top year nowSuffix suffix) yy (by unfold top; split <;> omega) digits
  have hc : candidate ≤ top year nowSuffix suffix := by unfold top; split <;> omega
  omega

-- Rows describe a missing tag condition, one that passes, or one that
-- fails. A date can trigger a refusal only in the first row.
def choose (tag : Option Bool) (date : Bool) := tag.getD date
def row : Option Bool → Nat
  | none => 0 | some false => 1 | some true => 2
def cells := [none, some false, some true].flatMap fun tag =>
  [false,true].map fun date => (choose tag date).toNat

def before (modified limit : Option Nat) : Bool :=
  match modified, limit with
  | some m, some t => decide (t < m)
  | _,_ => false

def cached (modified limit : Option Nat) (write : Bool) : Bool :=
  match modified, limit with
  | some m, some t => !write && decide (m ≤ t)
  | _,_ => false

-- An independent ordered rule. Ignore the corresponding date on presence,
-- even for an empty list or a nonmatching If-None-Match.
def spec (required excluded : Option Bool) (modified ius ims : Option Nat) (write : Bool) : Nat :=
  if required = some true then 412
  else if required = none ∧ before modified ius then 412
  else if excluded = some true then if write then 412 else 304
  else if excluded = none ∧ cached modified ims write then 304
  else 0

theorem ordered (required excluded : Option Bool) (modified ius ims : Option Nat) (write : Bool) :
    Conditions.decision (choose required (before modified ius))
      (choose excluded (cached modified ims write)) write =
      spec required excluded modified ius ims write := by
  have hw : cached modified ims true = false := by cases modified <;> cases ims <;> rfl
  cases required <;> cases excluded <;> cases write <;>
    simp [Conditions.decision,choose,spec,hw] <;> split <;> simp_all

theorem equalSecond (m : Nat) :
    spec none none (some m) (some m) (some m) false = 304 := by
  simp [spec,before,cached]

#print axioms latest
#print axioms ordered
end DateGate
