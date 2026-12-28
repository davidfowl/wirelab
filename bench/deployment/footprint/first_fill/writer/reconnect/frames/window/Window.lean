import Std

/- #296. Model the logical receive window, not the pool's physical capacity.
   Assume exclusive access, overlap-safe Span.CopyTo (source snapshot),
   and an active reader retaining its lease through each successful refill.
   The parser chooses the run. No proof of IL, I/O, EOF or cancellation. -/
namespace Window

abbrev Bytes := List UInt8
def unread (buf : Bytes) (pos stop : Nat) := (buf.drop pos).take (stop - pos)

def put (buf : Bytes) (atPos : Nat) (src : Bytes) : Bytes :=
  buf.take atPos ++ src ++ buf.drop (atPos + src.length)

private theorem write (buf src : Bytes) (p : Nat) (fits : p + src.length ≤ buf.length) :
    let out := put buf p src
    out.length = buf.length ∧ out.take (p + src.length) = buf.take p ++ src ∧
      ∀ i ≥ p + src.length, out.drop i = buf.drop i := by
  have size : (buf.take p ++ src).length = p + src.length := by
    rw [List.length_append, List.length_take, Nat.min_eq_left (by omega)]
  dsimp only [put]
  refine ⟨?_, ?_, ?_⟩
  · rw [List.length_append, size, List.length_drop]
    omega
  · rw [List.take_append_of_le_length (by omega), List.take_of_length_le (by omega)]
  · intro i hi
    have offset : i = (buf.take p ++ src).length + (i - (p + src.length)) := by omega
    rw [offset, List.drop_append, List.drop_drop, size]

-- A one-byte append is the same transfer with run = 1. Overlap is allowed
-- because the new unread suffix begins at or beyond the destination's end.
theorem scan (buf : Bytes) (count pos stop run : Nat) (before : count ≤ pos)
    (valid : pos ≤ stop) (bound : stop ≤ buf.length) (fits : run ≤ stop - pos) :
    let src := (buf.drop pos).take run
    let out := put buf count src
    count + run ≤ pos + run ∧ pos + run ≤ stop ∧ out.length = buf.length ∧
      out.take (count + run) = buf.take count ++ src ∧
      unread out (pos + run) stop = (unread buf pos stop).drop run := by
  have len : ((buf.drop pos).take run).length = run := by
    rw [List.length_take, List.length_drop, Nat.min_eq_left (by omega)]
  have h := write buf ((buf.drop pos).take run) count (by omega)
  dsimp only at h ⊢
  rw [len] at h
  refine ⟨by omega, by omega, h.1, h.2.1, ?_⟩
  unfold unread
  rw [h.2.2 (pos + run) (by omega), List.drop_take, List.drop_drop, Nat.sub_sub]

-- The server skips CopyTo when the source is already at count.
theorem noCopy (buf : Bytes) (count run : Nat) (fits : count + run ≤ buf.length) :
    put buf count ((buf.drop count).take run) = buf := by
  have len : ((buf.drop count).take run).length = run := by
    rw [List.length_take, List.length_drop, Nat.min_eq_left (by omega)]
  unfold put
  rw [len, ← List.take_add, List.take_append_drop]

-- The scalar path loads before advancing pos, then stores that exact byte.
theorem single (buf : Bytes) (count pos stop : Nat) (before : count ≤ pos)
    (valid : pos < stop) (bound : stop ≤ buf.length) :
    let b := buf[pos]'(by omega)
    let out := put buf count [b]
    out.take (count + 1) = buf.take count ++ [b] ∧
      unread out (pos + 1) stop = (unread buf pos stop).drop 1 := by
  have one := List.take_succ_eq_append_getElem (l := buf) (i := pos) (by omega)
  rw [List.take_add] at one
  have h := scan buf count pos stop 1 before (by omega) bound (by omega)
  dsimp only at h
  rw [List.append_cancel_left one] at h
  exact h.2.2.2

-- At pos = end, retain count bytes and offer [count,8192) to the stream.
-- The new cursor is count, the new end is count + received.length.
theorem refill (buf received : Bytes) (count : Nat) (window : buf.length = 8192)
    (room : count < 8192) (positive : 0 < received.length)
    (limit : received.length ≤ 8192 - count) :
    let out := put buf count received
    0 < 8192 - count ∧ count < count + received.length ∧ count + received.length ≤ 8192 ∧
      out.length = 8192 ∧ out.take count = buf.take count ∧
      unread out count (count + received.length) = received := by
  have h := write buf received count (by omega)
  dsimp only at h ⊢
  have len : (buf.take count).length = count := by
    rw [List.length_take, Nat.min_eq_left (by omega)]
  refine ⟨by omega, by omega, by omega, h.1.trans window, ?_, ?_⟩
  · have prefixEq := congrArg (List.take count) h.2.1
    rw [List.take_take, Nat.min_eq_left (by omega), List.take_append_of_le_length (by omega),
        List.take_take, Nat.min_self] at prefixEq
    exact prefixEq
  · unfold unread
    rw [← List.drop_take, h.2.1, List.drop_append_of_le_length (by omega),
        List.drop_eq_nil_of_le (by omega), List.nil_append]

-- A full prefix moves to a distinct lease before Fill starts again at 0.
theorem full (buf scratch received : Bytes) (window : buf.length = 8192)
    (lease : 8192 ≤ scratch.length) (positive : 0 < received.length)
    (limit : received.length ≤ 8192) :
    (put scratch 0 buf).take 8192 = buf ∧ 0 < 8192 - 0 ∧
      unread (put buf 0 received) 0 received.length = received := by
  have h := write scratch buf 0 (by omega)
  obtain ⟨space, _, _, _, _, contents⟩ := refill buf received 0 window (by decide) positive limit
  refine ⟨?_, space, ?_⟩
  · simpa [window] using h.2.1
  · simpa only [Nat.zero_add] using contents

-- Receiving at zero instead of count overwrites the saved byte.
#guard (put [65, 0] 0 [66]).take 1 ≠ [65]

end Window
