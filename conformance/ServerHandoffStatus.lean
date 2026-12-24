import ServerHandoffAdapter

-- A method cannot be both GET and CONNECT. The two nonempty wire
-- encodings project to the same payload flag even for zero decoded bytes.
def main : IO Unit := do
  let bits := [false, true]
  for method in ["CONNECT", "GET", "POST"] do
    for closing in bits do
      for expect in bits do
        for framing in ["empty", "fixed", "chunks"] do
          for host in bits do
            for nominated in bits do
              for offered in bits do
                let tunnel := method == "CONNECT"
                let payload := framing != "empty"
                let eligible := ServerCandidate.eligible tunnel (method == "GET") closing
                  expect payload (tunnel && host) nominated offered
                let status := if tunnel then (if eligible then 200 else 400)
                  else (if eligible then 101 else 403)
                let name := s!"gate.{method}.{closing.toNat}.{expect.toNat}.{framing}"
                IO.println s!"{name}.{host.toNat}.{nominated.toNat}.{offered.toNat} {status}"
