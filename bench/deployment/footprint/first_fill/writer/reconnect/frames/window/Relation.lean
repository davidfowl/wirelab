import Window
import WindowInput
import SplitLine

namespace WindowRelation
open StrictLine SplitLine

def encode (xs : Bytes) : Window.Bytes := xs.map (fun b => UInt8.ofNat b.val)

-- Prefix and unread input coexist until the saved line fills the window.
def holds (buf : Window.Bytes) (pos stop : Nat) (s : Loop) :=
  buf.length = WindowInput.room ∧ s.rev.length ≤ pos ∧ pos ≤ stop ∧ stop ≤ buf.length ∧
    buf.take s.rev.length = encode s.rev.reverse ∧
    Window.unread buf pos stop = encode s.buf

theorem limits : WindowInput.room = 8192 ∧ WindowInput.cap = WindowInput.room ∧
    WindowInput.spill = WindowInput.cap := by decide

-- A physical copy has the same effect as extending the logical
-- reversed list. In particular moving bytes never changes the suffix.
theorem extend (buf : Window.Bytes) (pos stop n : Nat) (s : Loop)
    (prior : holds buf pos stop s) (fits : n ≤ s.buf.length) :
    holds (Window.put buf s.rev.length ((buf.drop pos).take n)) (pos + n) stop
      { s with rev := (s.buf.take n).reverse ++ s.rev, buf := s.buf.drop n } := by
  obtain ⟨size, before, valid, bound, saved, input⟩ := prior
  have avail := congrArg List.length input
  simp only [Window.unread, List.length_take, List.length_drop, encode, List.length_map] at avail
  have room : n ≤ stop - pos := by omega
  have src : (buf.drop pos).take n = encode (s.buf.take n) := by
    have h := congrArg (List.take n) input
    simpa [Window.unread, List.take_take, Nat.min_eq_left room, encode] using h
  have step := Window.scan buf s.rev.length pos stop n before valid bound room
  dsimp only at step
  obtain ⟨next, last, len, result, remaining⟩ := step
  unfold holds
  dsimp only
  rw [List.length_append, List.length_reverse, List.length_take, Nat.min_eq_left fits,
      Nat.add_comm n s.rev.length, result, remaining, len, saved, src, input]
  exact ⟨size, next, last, bound, by simp [encode], by simp [encode]⟩

theorem scanned (buf : Window.Bytes) (pos stop cap : Nat) (s : Loop)
    (prior : holds buf pos stop s) (good : Good cap s) (hasBytes : s.buf ≠ [])
    (nonzero : s.stop ≠ 0) :
    let n := min (span s.stop s.buf) (cap - s.rev.length)
    holds (Window.put buf s.rev.length ((buf.drop pos).take n)) (pos + n) stop (copy cap s) := by
  apply extend buf pos stop _ s prior
  rw [(good.2 hasBytes nonzero).2]
  exact Nat.le_trans (Nat.min_le_left _ _) (List.takeWhile_prefix BufferedLine.text (l := s.buf)).length_le

theorem scalar (buf : Window.Bytes) (pos stop cap : Nat) (s : Loop) (b : Octet) (rest : Bytes)
    (prior : holds buf pos stop s) (input : s.buf = b :: rest)
    (content : StrictLineIL.compiled b s.cr = 1) (fits : s.rev.length < cap) :
    let t := { s with rev := b :: s.rev, buf := rest }
    byte cap s = .next t ∧
      holds (Window.put buf s.rev.length ((buf.drop pos).take 1)) (pos + 1) stop t := by
  refine ⟨by simp [byte, input, content, fits], ?_⟩
  have h := extend buf pos stop 1 s prior (by simp [input])
  simpa [input] using h

-- The actual read can be shorter than in the stock reader. Relate it
-- to the segmentation that the stream really delivered.
theorem resume (buf : Window.Bytes) (pos : Nat) (s : Loop) (c : Bytes) (cs : List Bytes)
    (prior : holds buf pos pos s) (empty : s.buf = []) (later : s.later = c :: cs)
    (positive : 0 < c.length) (room : s.rev.length < WindowInput.room)
    (fits : c.length ≤ WindowInput.room - s.rev.length) :
    ∃ t, refill s = some t ∧ holds (Window.put buf s.rev.length (encode c))
      s.rev.length (s.rev.length + c.length) t := by
  obtain ⟨size, _, _, _, saved, _⟩ := prior
  have len : (encode c).length = c.length := by simp [encode]
  have step := Window.refill buf (encode c) s.rev.length size room
    (by rw [len]; exact positive) (by rw [len]; exact fits)
  dsimp only at step
  rw [len] at step
  obtain ⟨_, more, bound, actual, keep, read⟩ := step
  have ne : c ≠ [] := by intro h; simp [h] at positive
  refine ⟨{ s with buf := c, later := cs, stop := if s.cr ∨ c.length = 1 then 0 else firstStop c }, ?_, ?_⟩
  · simp [refill, empty, later, ne]
  · exact ⟨actual, Nat.le_refl _, Nat.le_of_lt more, by rw [actual]; exact bound, keep.trans saved, read⟩

end WindowRelation
