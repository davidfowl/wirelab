"""Cross-check citations and emit a machine-readable index, never a prevention count."""
from pathlib import Path
from collections import Counter
import argparse,csv,json,re,hashlib
ROOT=Path(__file__).resolve().parent
PROJECT=ROOT.parent

# Each key identifies one obligation, not every possible cause of the incident.
links={
    'interim-limit':('BudgetGateIL.late',None,'tests/client/grant_checks.py','evidence/check-grant-count.py','evidence/source-end.log'),
    'early-final':('ExpectPool.across',None,'tests/models/pool_checks.py','lean/ExpectPool.lean','evidence/pool-wire.log'),
    'front-body':('ExpectPool.front',None,'tests/models/pool_checks.py','tla/check-pool.py','evidence/pool-wire.log'),
    'back-body':('ExpectPool.back',None,'tla/check-pool.py','tla/check-pool.py','evidence/pool-tlc.log'),
    'head-clock': ('PhaseClock.absolute',None,'tests/server/phase_checks.py','evidence/check-clock.py','evidence/phase-main.log'),
    'reuse-clock': ('PhaseClock.persistent',None,'tests/server/phase_checks.py','evidence/check-clock.py','evidence/persistent-phase.log'),
    'phase-clock': ('PhaseClock.noRenewal',None,'tests/server/phase_checks.py','evidence/check-clock.py','evidence/phase-main.log'),
    'pending-cr': ('BloodIR.sameState',None,'tests/framing/line_checks.py','evidence/check-line-split.py','evidence/head-cr.log'),
    'range-quota': ('RangeBudget.overLimit','beyondQuota','tests/server/range_checks.py','evidence/check-range-budget.py','evidence/range-budget.log'),
    'range-number': ('RangeBudget.intermediate',None,'tests/server/range_checks.py','evidence/check-range-budget.py','evidence/range-budget.log'),
    'drain': ('Ingress.drainError','drainFailed','tests/server/drain_checks.py','evidence/control.py','evidence/drain.log'),
    'chain': ('Codings.requestBoundary','mustRefuse','tests/framing/transfer_checks.py','verification/prove.sh','evidence/invite-proof.log'),
    'fold': ('Codings.ordered','codingSplit','tests/framing/section_checks.py','verification/prove.sh','evidence/section-live.log'),
    'line': ('StrictLineIL.completeIff','noBareLF','tests/framing/line_checks.py','evidence/check-line-control.py','evidence/line-live.log'),
    'account': ('Metadata.exactWithTrailers',None,'tests/server/metadata_checks.py','evidence/check-metadata.sh','evidence/metadata.log'),
    'trailers': ('Sections.noRecovery','needsFinalLF','tests/framing/section_checks.py','evidence/control.py','evidence/section-live.log'),
    'duplicates': ('Codings.duplicateReject','repeatedAnywhere','tests/framing/transfer_checks.py','verification/prove.sh','evidence/invite-proof.log'),
    'payload': ('StrictLineIL.payloadDelimiter','lineSuffix','tests/framing/line_checks.py','evidence/check-line-control.py','evidence/line-live.log'),
    'advertisement': ('SwitchIL.exitIff','onlyAdvertisement','tests/client/switch_intent.py','evidence/check-intent.py','evidence/intent.log'),
    'unsolicited': ('OrdinaryIL.refusal','noUnsolicited','tests/client/switch_intent.py','evidence/check-intent.py','evidence/intent.log'),
    'unattributed': (None,)*5
}
groups={
    '2008-2364':'interim-limit','2024-24791':'early-final',
    '2025-55702':'front-body','2025-31699':'back-body',
    '2018-12122':'head-clock','2019-5737':'reuse-clock','2020-8251':'phase-clock','2023-30589':'pending-cr',
    '2024-23326':'advertisement','2026-43974':'unsolicited',
    '2011-3192':'range-quota','2017-7529':'range-number',
    '2022-22720':'drain','2022-32213':'chain','2022-32215':'fold','2022-35256':'line',
    '2023-39326':'account','2023-46589':'trailers','2024-1135':'duplicates',
    '2024-22019':'account','2025-22871':'line','2025-43859':'payload',
    '2025-55315':'unattributed','2026-88092':'unattributed',
}
def require(ok,detail):
    if not ok: raise ValueError(detail)

# Only component claims. Neither a checked binary nor a successful
# component proof establishes the historical incident's entire invariant.
components={
    'interim-limit':('grant','GrantBridge.agreement','grant','Decision at a supplied count only. No proxy forwarding bound.'),
    'line':('lines','LineBridge.scanner','line','one octet at a time, model assumes correct iteration'),
    'payload':('lines','LineBridge.delimiter','line','caller must start at the exact end of the data'),
    'chain':('chain','ChainBridge.request','chain','ordered tokens and no Content-Length, prior syntax checks assumed'),
    'duplicates':('chain','ChainBridge.duplicate','chain','model consumes every classified token in order'),
    'fold':('chain','ChainBridge.agreement','chain','grouping after tokenization only, no obsolete folding proof'),
}

for key in ('head-clock', 'reuse-clock', 'phase-clock'):
    components[key] = ('clock', 'ClockBridge.agreement', 'clock',
                       'Remaining budget at a supplied elapsed time. Phase start, clock samples and scheduling assumed.')

def combined(key):
    if key=='interim-limit':
        proof=(ROOT/'grant-cached.log').read_text()
        claims=['BloodGrant.contract','GrantBridge.agreement','BudgetGateIL.late']
        require(all("'"+claim+"'" in proof for claim in claims) and 'sorryAx' not in proof and 'error:' not in proof,key)
        hashes={}
        for src in ('lean/BloodGrant.lean','lean/GrantBridge.lean','lean/BudgetGateIL.lean',
                    'lean/GateIL.lean','lean/Expect.lean','lean/Selector.lean','lean/Policy.lean',
                    'verification/grant_contract.py','verification/blood_grant.py','verification/budget_path.py',
                    'verification/ir/gate.template','verification/ir/upload_limit.template',
                    'src/blood/gate.blood','src/rattle/grant/src/lib.rt'):
            digest=hashlib.sha256((PROJECT/src).read_bytes()).hexdigest()
            require(digest+'  '+src in proof.splitlines(),src)
            hashes[src]=digest
        return dict(theorems=claims,source_sha256=hashes,log='evidence/grant-cached.log',
                    boundary='Extracted decision fragments only. Parsed status and counter supplied.',
                    detail='evidence/BLOOD-GRANT.md')
    log='evidence/combined-proof.log'
    proof=(PROJECT/log).read_text()
    hashes={}
    for src in ['lean/BloodIR.lean','verification/blood_ir.py','verification/grant_contract.py',
                'verification/ir/select.template','verification/ir/line_step.template','verification/ir/coding_step.template']:
        digest=hashlib.sha256((PROJECT/src).read_bytes()).hexdigest()
        require(Path(src).name+' '+digest in proof,src+' differs from joint proof run')
        hashes[src]=digest
    claims={'line':['sameState','exactBoundary'],'payload':['exactBoundary'],
            'chain':['request','regroup'],'fold':['regroup'],'duplicates':['duplicate']}[key]
    for name in claims:
        require(re.search(r'^theorem '+name+r'\b',(PROJECT/'lean/BloodIR.lean').read_text(),re.M),name)
        require("'BloodIR."+name+"'" in proof and 'sorryAx' not in proof and 'error:' not in proof,name)
    if key in ('line','payload'):
        require("'BloodIR.lostCR'" in proof,'missing split control')
    return dict(theorems=['BloodIR.'+name for name in claims],log=log,source_sha256=hashes,
                boundary='Restricted LLVM and CIL model with extracted Rattle contracts. Socket loops remain assumed.',
                detail='evidence/BLOOD-IR.md')

def component(key):
    if key=="pending-cr": key="line"
    if key not in components: return None
    crate,lemma,bridge,scope=components[key]
    module,name=lemma.split('.')
    proof=(ROOT/f'{bridge}-bridge.log').read_text()
    require(re.search(r'^theorem '+name+r'\b',(PROJECT/'lean'/f'{module}.lean').read_text(),re.M),lemma)
    require("'"+lemma+"'" in proof and 'sorryAx' not in proof and 'error:' not in proof,lemma)
    if crate == 'clock':
        for source in ('src/rattle/clock/src/lib.rt', 'verification/clock_contract.py',
                       'lean/PhaseClock.lean', 'lean/ClockBridge.lean'):
            digest = hashlib.sha256((PROJECT / source).read_bytes()).hexdigest()
            require(f'{source} {digest}' in proof.splitlines(), source + ' changed since the clock proof')
    packages=[crate]+(['framing'] if key in ('chain','duplicates','fold') else [])
    checks=[]
    for package in packages:
        src=f'src/rattle/{package}/src/lib.rt'
        digest=hashlib.sha256((PROJECT/src).read_bytes()).hexdigest()
        log=f'evidence/native-{package}.log'
        text=(PROJECT/log).read_text()
        require('lib.rt '+digest in text,src+' changed since the recorded proof')
        for step in ('theorem','typing'):
            require(re.search('^'+step+' [0-9a-f]{64}$',text,re.M),log)
        controls=re.findall(r'^Rattle rejected (\w+) with no theorem$',text,re.M)
        if package=='framing':
            # The sender's field-count controls are unrelated to these CVEs.
            require(set(controls)=={'missing_slot','wasted_slot','ambiguous_length','until_eof'},log)
            controls=[c for c in controls if c in ('ambiguous_length','until_eof')]
        require(len(controls)==2,log)
        checks.append(dict(source=src,sha256=digest,log=log,mutations=controls))
    if crate == 'clock':
        return dict(native_components=checks, lean=lemma, lean_log='evidence/clock-bridge.log',
                    scope=scope, translation='verification/clock_contract.py', cross_language=None,
                    library_regression='tests/library/deadlines.py')
    return dict(native_components=checks,lean=lemma,lean_log=f'evidence/{bridge}-bridge.log',
                scope=scope,translation='verification/grant_contract.py',cross_language=combined(key))

def multi_actor(key):
    # Related properties of local fixtures only. Do not imply incident replay.
    cases={
        'early-final':('AfterFinal','Written','skip','tests/models/after_final_checks.py',
            'Persistent empty-final branch requires writing the body before a successor. Go comparison only.'),
        'front-body':('ExpectPool','FrontBoundary','front','tla/check-pool.py',
            'No reuse with unread client body. Abstract lengths and a complete final response.'),
        'back-body':('ExpectPool','BackBoundary','back','tla/check-pool.py',
            'No reuse on the basis of downstream completion alone. Assumes observable origin consumption.'),
        'advertisement':('Switch','Consent','advert','tests/models/switch_model_checks.py',
            'A 200 advertisement alone cannot switch an Upgrade request. No Envoy filter model.'),
        'unsolicited':('Switch','Consent','unsolicited','tests/models/switch_model_checks.py',
            'An ordinary GET cannot switch on 101. No Gun process or mailbox model.'),
        'trailers':('Reuse','Complete','zero','tests/models/reuse_model_checks.py',
            'The streaming fixture cannot finish at the zero chunk. No Tomcat trailer size or recovery model.'),
        'drain':('Reuse','Boundary','data','tests/models/reuse_model_checks.py',
            'Serial reuse requires complete framing. No Apache input filter or failed drain model.'),
    }
    if key not in cases: return None
    name,prop,fault,replay,scope=cases[key]
    source=f'tla/{name}.tla'
    digest=hashlib.sha256((PROJECT/source).read_bytes()).hexdigest()
    log={'ExpectPool':'pool-tlc.log','AfterFinal':'after-final-tlc.log'}.get(name,'tlc.log')
    blocks=(ROOT/log).read_text().split('Model source '+name+' '+digest+'\n')[1:]
    blocks=[b.split('Model source ')[0] for b in blocks]
    require(any('Fault = "none"' in b and 'No error has been found' in b and
                '0 states left on queue' in b for b in blocks),source+' baseline')
    require(any(f'Fault = "{fault}"' in b and f'Invariant {prop} is violated' in b
                for b in blocks),source+' control '+fault)
    if name=='AfterFinal':
        # The model run and the replays were recorded separately. Match each
        # log to the files it used.
        shared=('lean/FixedDrain.lean','lean/AfterFinal.lean','tla/AfterFinal.cfg')
        for kept,files in (('after-final-tlc.inputs',(*shared,'tla/after_final_bridge.py','tla/state_graph.py',
                                                      'tla/check-after-final.py')),
                           ('after-final.inputs',(*shared,replay,'comparison/after_final.go'))):
            inputs=(ROOT/kept).read_text().splitlines()
            for f in files:
                require(hashlib.sha256((PROJECT/f).read_bytes()).hexdigest()+' '+f in inputs,f)
        require(any('Fault = "none"' in b and 'Lean checked 52 TLC states, 45 available move sets' in b
                    and 'One-way inclusion accepted' in b and 'sorryAx' not in b for b in blocks),'move comparison')
        for changed in ('wait','suppress'):
            require(any('Changed schedule '+changed in b and 'Deadlock reached' in b for b in blocks),changed)
        replays=(ROOT/'after-final.log').read_text()
        require('Go comparison, six early empty responses' in replays,'missing Go comparison')
        require(replays.count('16 stream exchanges, four acknowledged prefixes')==3,'missing server replay')
    if name=='ExpectPool':
        view=hashlib.sha256((PROJECT/'lean/PoolView.lean').read_bytes()).hexdigest()
        require(any('Fault = "none"' in b and 'Lean source PoolView '+view in b and
                    'Lean checked 80 projected TLC rows' in b and "'PoolView.noExact'" in b
                    and 'sorryAx' not in b for b in blocks),'projection evidence')
        require(any('Fault = "sent"' in b and 'Even complete forwarding failed' in b and
                    'Invariant BackBoundary is violated' in b for b in blocks),'forwarding control')
    require((PROJECT/replay).is_file(),replay)
    return dict(source=source,source_sha256=digest,property=prop,mutation=fault,
                scope=scope,log='evidence/'+log,regression=replay,bounded=True)

def collect():
    sources=json.loads((ROOT/'record-sources.json').read_text())
    versions=json.loads((ROOT/'record-versions.json').read_text())
    inventory=json.loads((ROOT/'inventory.json').read_text())
    require(sources['archive_sha256']==inventory['sha256'],'archive mismatch')
    with (ROOT/'candidates.csv').open() as stream:
        candidates={}
        for row in csv.DictReader(stream):
            uid=row['record']
            require(uid not in candidates,'duplicate candidate '+uid)
            candidates[uid]=row['matched_signals']
    require(len(candidates)==inventory['unique_candidates'],'candidate count mismatch')
    counts=Counter(k for v in candidates.values() for k in v.split('|'))
    require(dict(counts)==inventory['overlapping_signals'],'signal counts mismatch')
    baseline=set(candidates)
    handoff=json.loads((ROOT/'switch-screen.json').read_text())
    require(handoff['archive_sha256']==inventory['sha256'],'switch archive mismatch')
    for uid,item in handoff['records'].items():
        require(item['baseline'] is (uid in candidates),'switch overlap '+uid)
        if uid in sources['records']:
            require(item['record_sha256']==sources['records'][uid]['record_sha256'],uid)
        candidates[uid]='|'.join(filter(None,[candidates.get(uid,''),*item['signals']]))
    from phase_screen import RULES
    phase=json.loads((ROOT/'phase-screen.json').read_text())
    require(phase['archive_sha256']==inventory['sha256'] and phase['published']==inventory['published'],'clock archive mismatch')
    require(phase['rules']==RULES,'clock rules changed')
    for uid,item in phase['records'].items():
        require(item['baseline'] is (uid in baseline),'clock overlap '+uid)
        require(item['signals'] and item['signals']==[k for k in RULES if k in item['signals']],uid)
        require(re.fullmatch('[a-f0-9]{64}',item['record_sha256']),uid)
        if uid in sources['records']:
            require(item['record_sha256']==sources['records'][uid]['record_sha256'],uid)
        candidates[uid]='|'.join(filter(None,[candidates.get(uid,''),*item['signals']]))
    from interim_screen import RULES
    interim=json.loads((ROOT/'interim-screen.json').read_text())
    require(interim['archive_sha256']==inventory['sha256'] and interim['published']==inventory['published'],'interim archive mismatch')
    require(interim['rules']==RULES,'interim rules changed')
    for uid,item in interim['records'].items():
        require(item['baseline'] is (uid in baseline),'interim overlap '+uid)
        require(item['signals'] and item['signals']==[k for k in RULES if k in item['signals']],uid)
        require(re.fullmatch('[a-f0-9]{64}',item['record_sha256']),uid)
        if uid in sources['records']:
            require(item['record_sha256']==sources['records'][uid]['record_sha256'],uid)
        candidates[uid]='|'.join(filter(None,[candidates.get(uid,''),*item['signals']]))
    require(len(candidates)==1490,'review count changed')
    entries={}
    for row in (ROOT/'CASES.md').read_text().splitlines():
        if not row.startswith('| [CVE-'): continue
        source,norm,policy,limits=map(str.strip,row.strip('|').split('|'))
        uid=re.match(r'\[(CVE-\d+-\d+)\]',source)[1]
        require(uid in candidates and uid not in entries and 'rfc-editor.org/rfc/' in norm,uid)
        key=groups[uid[4:]]
        lean,antt,live,control,log=links[key]
        if lean:
            module,name=lean.split('.')
            text=(PROJECT/'lean'/f'{module}.lean').read_text()
            require(re.search(r'^theorem '+name+r'\b',text,re.M),lean)
        if key in ('early-final','front-body','back-body'):
            digest=hashlib.sha256((PROJECT/'lean/ExpectPool.lean').read_bytes()).hexdigest()
            require(digest+' lean/ExpectPool.lean' in (ROOT/'pool.inputs').read_text().splitlines(),lean)
            proof=(ROOT/'pool-proof.log').read_text()
            require("'"+lean+"'" in proof and 'sorryAx' not in proof and 'error:' not in proof,lean)
        if antt:
            require('pub '+antt+' :' in (PROJECT/'antt/src/Lib.antt').read_text(),antt)
        for f in [live,control,log]:
            if f: require((PROJECT/f).is_file() and (PROJECT/f).stat().st_size>0,f)
        entries[uid]=dict(source_markdown=source,signals=candidates[uid].split('|'),
            record=sources['records'][uid],version_declarations=versions[uid],
            rfc_markdown=norm,project_policy=policy,evidence_limits_markdown=limits,
            related_property=key,tla=multi_actor(key),lean=lean,standalone_antt=antt,
            regression=live,related_control=control,evidence=log,
            component_proof=component(key),native_rattle_verified=False,end_to_end_prevention_proved=False)
        if key == 'account':
            # A public API replay can exist without a native component proof.
            library = 'tests/library/chunk_metadata.py'
            require((PROJECT/library).is_file(), library)
            entries[uid]['library_regression'] = library
        if key in ('front-body', 'back-body'):
            # The models state the rules. Our proxies show them on sockets.
            library = 'tests/library/proxy.py'
            require('and no 100' in (PROJECT/library).read_text(), library)
            entries[uid]['library_regression'] = library
        if key == 'unattributed':
            # No confirmed cause, so no property is attributed. The requests we
            # chose still have a public test and altered builds that must fail it.
            library, altered = 'tests/library/cve_public.py', 'evidence/check-cve-public.py'
            for f in (library, altered):
                require(uid in (PROJECT/f).read_text(), f + ' does not name ' + uid)
            entries[uid].update(library_regression=library, related_control=altered)
    require(entries.keys()==versions.keys()==sources['records'].keys()=={'CVE-'+x for x in groups},'case sets differ')
    return dict(archive_sha256=sources['archive_sha256'],records=entries)

def update_summary(index, check):
    records = index['records']
    def count(*keys):
        return sum(all(entry[key] for key in keys) for entry in records.values())

    start, end = '<!-- cve-summary -->', '<!-- /cve-summary -->'
    path = PROJECT / 'README.md'
    text = path.read_text()
    require(text.count(start) == text.count(end) == 1 and text.index(start) < text.index(end),
            'missing CVE summary markers')
    summary = (
        f"The [index](evidence/case-index.json) tracks **{len(records)} CVEs**. "
        f"{count('lean', 'regression', 'related_control')} link to a Lean property, a regression and a negative control. "
        f"{count('component_proof')} link to a native Rattle component proof and {count('tla')} to a TLA+ model. "
        f"These groups overlap. **{count('end_to_end_prevention_proved')} have an end-to-end prevention proof.**"
    )
    updated = text.split(start)[0] + start + '\n' + summary + '\n' + end + text.split(end)[1]
    if check:
        require(text == updated, 'README CVE counts are stale. Run python evidence/case_index.py')
    elif updated != text:
        path.write_text(updated)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='fail on a stale index without rewriting it')
    args=parser.parse_args()
    index=collect()
    update_summary(index, args.check)
    from case_tests import render
    table = ROOT / 'CVE-TESTS.md'
    markdown = render(index)
    if args.check:
        require(table.read_text() == markdown, 'case test map is stale. Run python evidence/case_index.py')
    else:
        table.write_text(markdown)
    dest=ROOT/'case-index.json'
    encoded=json.dumps(index,indent=2,sort_keys=True)+'\n'
    if args.check: require(dest.read_text()==encoded,'case index is stale')
    else: dest.write_text(encoded)
    print(len(index['records']),'mapped records. Source sets and referenced declaration names agree. Proof execution is separate.')
