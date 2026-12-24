import Policy
namespace Capability
-- 0 permits the next HTTP step. Nonzero values are final status codes.
def status : Wire.Mode → Bool → Nat
  | .chunks, true => 501
  | .chunks, false | .fixed, false | .empty, false => 0
  | _, _ => 400

def modes : List Wire.Mode := [.empty,.fixed,.chunks,.eof,.switch,.reject]
def cells := modes.flatMap fun m => [status m false,status m true]
end Capability
