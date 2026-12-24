"""Check the recorded evidence for walkthrough pages 43 to 45 and 47 without running TLC."""
from pathlib import Path
from hashlib import sha256
import re

root = Path(__file__).resolve().parents[1]
def read(name):
    return (root/name).read_text()

def require(value,detail):
    if not value:
        raise ValueError(detail)

def runs(name):
    digest=sha256((root/'tla'/f'{name}.tla').read_bytes()).hexdigest()
    sections=read('evidence/tlc.log').split('Model source ')[1:]
    return [s for s in sections if s.startswith(name+' '+digest+'\n')]

def study():
    records=runs('Reframe')
    require(len(records)==6,'missing or stale framing runs')
    weak,strict=[s for s in records if 'Fault = "swap"' in s]
    require('INVARIANTS Boundary Count Suffix\n' in weak and
            '188 distinct states found, 0 states left on queue' in weak and
            'No error has been found' in weak,'weak contract did not pass')
    require('Error: Invariant Content is violated.' in strict,'strong contract did not detect permutation')
    state=strict.split('State 11:')[1].split('\n\n')[0]
    for fact in ['data = <<1, 2>>','body = <<2, 1>>','wire = <<2, 1, 9>>','done = TRUE']:
        require(fact in state,fact)
    live=read('evidence/reframe-native.log')
    require(live.count('48 request schedules preserved')==3 and
            live.count('16 response projections preserved')==3 and
            'rattle/bazel-bin/wire' in live,'incomplete endpoint evidence')
    rejected,=[s for s in runs('Continue') if 'Error: Invariant NoRejectedBody is violated' in s]
    trace=rejected.split('State 4:')[1].split('\n\n')[0]
    for fact in ['origin = <<417>>','wire = <<100>>','seen = 1','sent = 1']:
        require(fact in trace,fact)
    grant=read('evidence/native-grant.log')
    digest=sha256((root/'src/rattle/grant/src/lib.rt').read_bytes()).hexdigest()
    require('lib.rt '+digest in grant and 'Rattle rejected repeat with no theorem' in grant,
            'stale native control')
    lean=read('evidence/grant-bridge.log')
    require("'GrantBridge.release'" in lean and 'sorryAx' not in lean,'missing release proof')
    require('Lean rejected replacing byte equality' in read('evidence/reframe-lean.log'),'missing Lean control')
    trial=read('evidence/request-weak.log')
    framing=sha256((root/'src/rattle/framing/src/lib.rt').read_bytes()).hexdigest()
    require('original framing '+framing in trial and 'sorryAx' not in trial,'stale framing experiment')
    for theorem in ('strong','gap','twoAnswers','badSender'):
        require("'RequestWeak."+theorem+"'" in trial and 'theorem '+theorem in read('lean/RequestWeak.lean'),theorem)
    bodies=re.findall(r'^framing\.rtb ([0-9a-f]{64})$',trial,re.M)
    contracts=re.findall(r'^framing\.contracts ([0-9a-f]{64})$',trial,re.M)
    require(len(bodies)==2 and bodies[0]==bodies[1],'sender body changed')
    require(len(contracts)==2 and contracts[0]!=contracts[1],'contract unchanged')
    stages=['Observed refusal before connect','strict framing Theorem','Rejected     goal',
            'extra ≡ 98 → length ≡ true → result ≡ 0','weakened framing Typing','weakened wire Verdict',
            'wire.verdict ','Observed 101 fields on loopback']
    for stage in stages:
        require(stage in trial,stage)
        trial=trial.split(stage,1)[1]
    caller=read('evidence/request-fields.log')
    for fact in ['Caller inspection caught the incorrect argument','caller proof still passes and 101 fields reached loopback']:
        require(fact in caller,fact)
    print('Page 47 matches the recorded Rattle, Lean, C# and wire controls.')
    pages=[page for page in read('walkthrough.html').split('<section hidden>')
           if re.match(r'\s*<small>4[3457] &nbsp;',page)]
    require(len(pages)==4,'Missing study pages')
    for page in pages:
        for path in re.findall(r'href="([^"]+)"',page):
            require((root/path).is_file(),path)
    print('Pages 43–45 match the recorded TLC traces, native grant control, Lean checks and 192 endpoint tests.')

if __name__=='__main__':
    study()
