import Std

namespace UpgradeRule

-- RFC 9110 §7.8 and RFC 9112 §6.3. A complete request includes the
-- trailer terminator. The local policy also requires a live connection.
-- A CONNECT must use the tunnel callback. Other methods require a selected
-- offer. This is eligibility before status, envelope, write and flush checks.
abbrev Eligible (closing complete draining tunnel connect selected : Bool) : Prop :=
  closing = false ∧ complete = true ∧ draining = false ∧
  tunnel = connect ∧ (connect = false → selected = true)

end UpgradeRule
