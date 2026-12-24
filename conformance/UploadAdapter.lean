import UploadPolicy

-- Replace stop with your implementation's decision. The input is a valid
-- ordinary response status and a flag for a concurrent upload writer.
namespace UploadCandidate

def stop : UploadPolicy.Stop := fun status writing => writing && decide (status ≥ 400)

theorem refines : UploadPolicy.Refines stop := by
  intro status writing lo hi
  cases writing <;> simp [stop] <;> omega

end UploadCandidate
