-- Model the operation your listener permits for each occupied slot.
-- 0 interrupts reads, 1 keeps the exchange alive, 2 interrupts both directions.
def shutdownSpec (active expired : Bool) (result : Nat) : Prop :=
  result = if expired then 2 else if active then 1 else 0
