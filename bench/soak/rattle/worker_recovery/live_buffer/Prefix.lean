import Std

namespace LiveBuffer

-- Each list element is the length already copied into one body. For
-- the interval in which clients withhold the tail, the diagnostic
-- counts exactly the bodies one byte short of the declared length.
def waiting (size : Nat) (xs : List Nat) : Nat :=
  xs.countP (fun n => n + 1 == size)

theorem payload (size : Nat) (xs : List Nat) (h : waiting size xs = xs.length) :
    xs.sum + xs.length = xs.length * size := by
  induction xs with
  | nil => simp
  | cons n ns ih =>
    have bound : waiting size ns ≤ ns.length := List.countP_le_length
    have step : waiting size (n :: ns) =
        waiting size ns + if n + 1 == size then 1 else 0 := by
      simp [waiting, List.countP_cons]
    have len : (n :: ns).length = ns.length + 1 := rfl
    split at step
    · rename_i hn
      have same : n + 1 = size := by simpa using hn
      have rest : waiting size ns = ns.length := by omega
      have eq := ih rest
      simp only [List.sum_cons, List.length_cons, Nat.succ_mul]
      omega
    · omega

-- The same grants can cover zero copied bytes or every paused prefix.
example :
    let empty := List.replicate 8 0
    let paused := List.replicate 8 4194303
    empty.length * 4194304 = paused.length * 4194304 ∧
    waiting 4194304 empty = 0 ∧ waiting 4194304 paused = 8 ∧
    paused.sum = 33554424 := by decide

-- A server interval is nested in a client exchange. The difference
-- includes both ends of the connection and cannot isolate CPU time.
theorem clocks (sent start stop received : Nat)
    (a : sent ≤ start) (b : start ≤ stop) (c : stop ≤ received) :
    received - sent = (start - sent) + (stop - start) + (received - stop) := by omega

#print axioms payload
#print axioms clocks

end LiveBuffer
