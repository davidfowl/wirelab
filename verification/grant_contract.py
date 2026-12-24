"""Translate only the comparison/implication subset in the native grant, framing and line contracts."""
from pathlib import Path
import re,sys
source=Path(sys.argv[1]).read_text()
header='#[total]\npub fn step(sent: bool, status: usize, seen: usize) -> u8\n'
spec='def grantSpec (sent : Bool) (status seen result : Nat) : Prop :='
if sys.argv[3:]==['--lines']:
    header='#[total]\npub fn step(octet: u8, after: bool) -> u8\n'
    spec='def lineSpec (octet : Nat) (after : Bool) (result : Nat) : Prop :='
elif sys.argv[3:]==['--framing']:
    header='#[total]\npub fn select(role: u8, te: u8, cl: u8) -> u8\n'
    spec='def frameSpec (role te cl result : Nat) : Prop :='
elif sys.argv[3:]==['--chain']:
    header='#[total]\npub fn step(state: usize, chunked: bool) -> usize\n'
    spec='def chainSpec (state : Nat) (chunked : Bool) (result : Nat) : Prop :='
elif sys.argv[3:]==['--request-fields']:
    header='#[total]\npub fn request_fields(extra: usize, length: bool) -> u8\n'
    spec='def fieldSpec (extra : Nat) (length : Bool) (result : Nat) : Prop :='
elif sys.argv[3:]: raise ValueError('Unknown contract')
if source.count(header)!=1: raise ValueError('Expected exactly one total function')
clauses=source.split(header)[1].split('\n{',1)[0].splitlines()
def translate(atom):
    if not re.fullmatch(r'(?:(?:sent|after|chunked|length) ≡ (?:true|false)|(?:result|seen|status|octet|role|te|cl|state|extra|[0-9]+) (?:≡|≤|<) (?:result|seen|status|octet|role|te|cl|state|extra|[0-9]+))',atom):
        raise ValueError(atom)
    return atom.replace('≡','=')
with Path(sys.argv[2]).open('w') as out:
    print(spec,file=out)
    lines=[]
    for clause in clauses:
        raw=re.fullmatch(r'    ensures \{ (.+) \}',clause)
        if not raw: raise ValueError(clause)
        lines.append('  ('+' → '.join(map(translate,raw[1].split(' → ')))+')')
    print(' ∧\n'.join(lines),file=out)
