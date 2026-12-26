import bench.soak.rattle.worker_recovery.live_buffer.Prefix

namespace BodySize

-- One last byte is outstanding per upload. Assuming the server's
-- full-length charges, the reported free balance accounts for those
-- outstanding bytes even on a ledger that never reaches zero.
theorem account (size budget free : Nat) (xs : List Nat)
    (paused : LiveBuffer.waiting size xs = xs.length)
    (charged : free + xs.length * size = budget) :
    free + xs.sum + xs.length = budget := by
  rw [Nat.add_assoc, LiveBuffer.payload size xs paused, charged]

example (xs : List Nat) (eight : xs.length = 8)
    (paused : LiveBuffer.waiting 4096 xs = 8) :
    33521664 + xs.sum + 8 = 33554432 := by
  have h := account 4096 33554432 33521664 xs
    (by rw [paused, eight]) (by rw [eight])
  rwa [eight] at h

example (xs : List Nat) (eight : xs.length = 8)
    (paused : LiveBuffer.waiting 4194304 xs = 8) :
    0 + xs.sum + 8 = 33554432 := by
  have h := account 4194304 33554432 0 xs
    (by rw [paused, eight]) (by rw [eight])
  rwa [eight] at h

#print axioms account
end BodySize
