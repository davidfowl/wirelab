import TrailerGate
import ResponseHead

namespace TrailerEnvelope
open Trailers ResponseField ResponseHead
abbrev Field := TrailerPairs.Field
def key (f : Field) := f.name.map FieldValue.lower

-- Keep the first spelling of each distinct name for the declaration.
-- This operation never touches the ordered occurrences sent after the body.
def first (seen : List Bytes) : List Field → List Field
  | [] => []
  | f :: fs =>
    if key f ∈ seen then first seen fs
    else f :: first (key f :: seen) fs

theorem membership (seen : List Bytes) (fs : List Field) (k : Bytes) :
    k ∈ (first seen fs).map key ↔ k ∈ fs.map key ∧ k ∉ seen := by
  induction fs generalizing seen with
  | nil => simp [first]
  | cons f fs ih =>
    rw [first]
    split <;> by_cases same : k = key f <;> simp_all [List.map_cons, ih]

theorem once (seen : List Bytes) (fs : List Field) :
    ((first seen fs).map key).Nodup := by
  induction fs generalizing seen with
  | nil => simp [first]
  | cons f fs ih =>
    rw [first]
    split
    · exact ih seen
    · simp [membership, ih]

def join : List Field → Bytes
  | [] => []
  | f :: fs => f.name ++ (if fs.isEmpty then [] else [44,32]) ++ join fs

theorem safe (fs : List Field) : ∀ b ∈ join fs, b ≠ 13 ∧ b ≠ 10 := by
  induction fs with
  | nil => simp [join]
  | cons f fs ih =>
    intro b hb
    rw [join] at hb
    rcases List.mem_append.mp hb with front | back
    · rcases List.mem_append.mp front with name | separator
      · exact (f.safeName b name).2
      · split at separator
        · simp at separator
        · simp at separator
          rcases separator with rfl | rfl <;> decide
    · exact ih b back

def announcement (ts : List Field) : Field :=
  ⟨ascii "Trailer", join (first [] ts), by decide, by decide, safe _⟩

def transfer : Field :=
  ⟨ascii "Transfer-Encoding", ascii "chunked", by decide, by decide, by decide⟩

def headFields (d : Stamp) (early close : Bool) (app ts : List Field) :=
  leading d early close app ++ [transfer, announcement ts]

theorem declarationFits (ts : List Field) :
    width (announcement ts) ≤ 8192 ↔ (join (first [] ts)).length ≤ 8183 := by
  rw [ResponseField.measure]
  change 7 + 2 + (join (first [] ts)).length ≤ 8192 ↔ _
  omega

-- Reuse the capacity helper with its length flag set. Transfer-Encoding
-- occupies that slot, then the announcement consumes one additional slot.
theorem budget (s cap : Nat) (d : Stamp) (early close : Bool) (app ts : List Field)
    (slots : capacitySpec close true cap) :
    let hs := headFields d early close app ts
    ResponseBudget.receiver s (hs.map width) = true ↔
      app.length + 1 ≤ cap ∧ (∀ w ∈ hs.map width, w ≤ 8192) ∧
      (start s ++ write hs).length ≤ 65536 := by
  intro hs
  have count : hs.length + cap = app.length + 101 := by
    cases early <;> cases close <;> simp [capacitySpec] at slots <;>
      simp [hs, headFields, leading, slots] <;> omega
  rw [headSize]
  simp only [ResponseBudget.receiver, Sections.exactCharge, Sections.fits,
    ResponseBudget.headBytes, List.length_map]
  split <;> constructor <;> rintro ⟨a,b,c⟩ <;>
    exact ⟨by first | assumption | omega, by first | assumption | omega, by omega⟩

-- The last-chunk line and the preceding data delimiter lie outside
-- the trailer section's own limit. Its final blank line is inside.
theorem trailerBudget (ts : List Field) :
    Sections.finish (Sections.feed (some ⟨65536,100⟩) (ts.map width)) = true ↔
      (∀ w ∈ ts.map width, w ≤ 8192) ∧ ts.length ≤ 100 ∧ (write ts).length ≤ 65536 := by
  simp [Sections.exactCharge, Sections.fits, size]

theorem unspace (fs : List Field) :
    ResponseSections.normalized (fs.map spaced) = ResponseSections.normalized fs := by
  have strip (v : Bytes) : FieldValue.trim (32 :: v) = FieldValue.trim v := by
    simpa using FieldValue.padding [32] v [] (by simp [FieldValue.ows]) (by simp)
  simp [ResponseSections.normalized, Function.comp_def, spaced, FieldValue.normalize, strip]

theorem roundTrip (s p : Nat) (head n w : Bool) (d : Stamp) (early close : Bool)
    (app ts : List Field) (body next : Bytes) (packets : List Bytes)
    (plan : outboundSpec s body.length head p)
    (enabled : trailerSpec p n w (!ts.isEmpty) 1)
    (wire : packets.flatten = write (headFields d early close app ts) ++
      TrailerBody.frame (Writes.chunks [body]) (write ts ++ next)) :
    Wire.decide (Wire.responseRole head false s) .chunked .absent = .chunks ∧
    ResponseSections.receive ((Writes.chunks [body]).length + 1) [] packets =
      some (⟨ResponseSections.normalized (headFields d early close app ts), body,
        ResponseSections.normalized ts⟩, next) := by
  have gate : trailerSpec p n w (!(ts.map spaced).isEmpty) 1 := by cases ts <;> exact enabled
  have result := TrailerGate.delivery s p head n w ((headFields d early close app ts).map spaced)
    (ts.map spaced) body next packets plan gate wire
  simpa only [unspace] using result.2

#print axioms membership
#print axioms once
#print axioms declarationFits
#print axioms budget
#print axioms trailerBudget
#print axioms roundTrip
end TrailerEnvelope
