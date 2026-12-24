import DispatchIL
import OrdinaryIL
import CloseIL
import NoticeBytes

namespace NoticeIL
open NoticeBytes
open DispatchIL (Verb load)

-- Three reflected blocks. The extractor resolves all three relative
-- branches to the test, increment and the existing Head argument block.
def recognized : Bool :=
  init == [2,0x16,0x7d] ++ close ++ [2,0x16,0x7d] ++ counter ++ [0x38] ++ jumpTest &&
  inspectReply == [0x12,7,0x28] ++ result ++ [0x13,6,2,0x11,6,0x7b] ++ item1 ++
    [0x7d] ++ reply ++ [0x11,6,0x7b] ++ item2 ++ [0x0d,0x11,6,0x7b] ++ item3 ++
    [0x13,4,0x11,6,0x7b] ++ item4 ++ [0x13,5,2] ++ load close ++
    [0x11,5,0x60,0x7d] ++ close ++ load reply ++ [0x20,threshold,0,0,0,0x3f] ++ jumpIncrement &&
  loop == load counter ++ [0x13,incrementSlot,2,0x11,incrementSlot,0x17,0x58,0x7d] ++ counter ++
    load counter ++ [0x1f,quota,0x3e] ++ jumpReader ++ [0x72] ++ message ++
    [0x73] ++ error ++ [0x7a] && quota < 128

theorem shape : recognized = true := by rfl
theorem limit : threshold = 200 := by rfl
theorem capacity : quota = 16 := by rfl

abbrev Reply := Nat × Bool
def follow (method : Verb) (i : Nat) (closing : Bool) : List Reply → Option (Nat × Bool × Bool)
  | [] => none
  | (status,stop) :: rest =>
    if !recognized || i > quota || OrdinaryIL.throws status != some false ||
        CloseIL.refuse status stop false != some false then none
    else if status < threshold then follow method (i+1) (closing || stop) rest
    else (DispatchIL.headFlag method).map fun h => (status,h,closing || stop)

def Notice (p : Reply) := 100 ≤ p.1 ∧ p.1 < 200 ∧ p.1 ≠ 101

theorem accepts (status : Nat) (h : status ≠ 101) :
    OrdinaryIL.throws status = some false := by
  change some (status == 101) = some false
  simp [h]

theorem prefixRule (method : Verb) (i : Nat) (closing : Bool) (xs : List Reply)
    (valid : ∀ x ∈ xs, Notice x) (code : Nat) (final : 200 ≤ code)
    (stop : Bool) (later : List Reply) :
    follow method i closing (xs ++ (code,stop) :: later) =
      if i + xs.length ≤ 16 ∧ xs.any Prod.snd = false then
        some (code,decide (method = .headOnly),closing || stop)
      else none := by
  induction xs generalizing i closing with
  | nil =>
    by_cases ok : i ≤ 16 <;>
      simp [follow,shape,CloseIL.exactRule,capacity,limit,accepts code (by omega),DispatchIL.method,
            Nat.not_lt.mpr final,ok]
  | cons x xs ih =>
    obtain ⟨n,b⟩ := x
    have h := valid (n,b) (by simp)
    change 100 ≤ n ∧ n < 200 ∧ n ≠ 101 at h
    have tail : ∀ x ∈ xs, Notice x := fun x hx => valid x (by simp [hx])
    by_cases ok : i ≤ 16
    · have count : i+1+xs.length = i+(xs.length+1) := by omega
      cases b <;> simp [follow,shape,CloseIL.exactRule,capacity,limit,accepts n h.2.2,h.2.1,Nat.not_lt.mpr ok,ih _ _ tail,
        count,Bool.or_assoc]
      rw [count]
      rfl
    · have full : ¬ i + (xs.length+1) ≤ 16 := by omega
      simp [follow,shape,capacity,full,ok]

theorem terminalClose (method : Verb) (i : Nat) (closing : Bool)
    (code : Nat) (interim : code < 200) (later : List Reply) :
    follow method i closing ((code,true) :: later) = none := by
  simp [follow,CloseIL.exactRule,interim]

theorem noSwitch (method : Verb) (i : Nat) (closing stop : Bool) (later : List Reply) :
    follow method i closing ((101,stop) :: later) = none := by
  simp [follow,OrdinaryIL.refusal]

#print axioms shape
#print axioms limit
#print axioms capacity
#print axioms prefixRule
#print axioms terminalClose
#print axioms noSwitch
end NoticeIL
