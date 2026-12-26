"""Re-run native Rattle on the native contract libraries and temporary mutations.

Uses the checked logic and core contracts prepared by Bazel. The independent
run checks theorem and typing, but only a full executable build links a verdict.
"""
from pathlib import Path
import hashlib,os,subprocess,tempfile,sys
ROOT=Path(__file__).resolve().parents[1]
TOOL=ROOT.parent/'.tools/rattle/rattle/build/rattle'
crates = ('grant', 'lines', 'framing', 'chain', 'upgrade', 'reset', 'clock', 'outbound', 'declaration')
CRATE = next((name for name in crates if '--' + name in sys.argv), 'grant')
PACKAGE=ROOT/'src/rattle'/CRATE
SOURCE=PACKAGE/'src/lib.rt'
PROOFS=PACKAGE/'proofs/Lib.antt'
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda:f.read(1048576),b''): h.update(chunk)
    return h.hexdigest()

def run(work,base):
    out=base/'bazel-out/k8-fastbuild/bin/external/rattle+'
    logic=out/'bazel'
    core=out/'library/core/core'
    flags=['--crate-name',CRATE,'--threads','2','--logic-hashes',str(logic/'logic.hashes'),
           '--checked-logic',str(logic/'checked_logic')]
    for mapping in (ROOT/'evidence/rattle-logic.txt').read_text().splitlines():
        # Bazel rebuilds the execroot external/ links during analysis.
        # Resolve each mapping once before running the original and controls.
        name,path=mapping.split('=',1)
        resolved=(base/path).resolve(strict=True)
        flags+=['--logic',f'{name}={resolved}']
    flags+=['--contracts',str(core)+'.contracts']
    interfaces=['--interface',str(core)+'.rti']
    if CRATE=='declaration':
        for name in ('os','access','global','alloc','heap','std'):
            flags+=['--contracts',str(out/'library'/name/(name+'.contracts'))]
        interfaces+=['--interface',str(out/'library/std/std.rti')]
    else:
        interfaces+=['--codegen-interface',str(core)+'.rtc']
    for path in (TOOL,SOURCE,PROOFS,logic/'logic.hashes'):
        print(path.name,digest(path))
    def theorem(source,output):
        return subprocess.run([str(TOOL),'theorem',*flags,'--output',str(output),
            *interfaces,
            '--antt','Lib.antt='+str(PROOFS),'--untracked',str(source)],
            cwd=base,capture_output=True,text=True)
    first=work/(CRATE+'.theorem')
    p=theorem(SOURCE,first)
    if p.returncode: raise RuntimeError(p.stdout+p.stderr)
    print('theorem',digest(first))
    typed=work/(CRATE+'.typed')
    subprocess.run([str(TOOL),'typing',*flags,'--output',str(typed),str(first)],cwd=base,check=True)
    print('typing',digest(typed))
    if CRATE=='declaration':
        controls=[
            ('separator','b", "', 'b"; "', ['0 < length dst.old']),
            ('inverted','if !dst.is_empty()', 'if dst.is_empty()', ['length dst.old']),
            ('omitted','dst.extend_from_slice(name);', '', ['length dst.old'])]
    elif CRATE=='clock':
        live = '    ensures { elapsed < limit → result ≡ limit - elapsed }\n'
        source = SOURCE.read_text()
        if source.count(live) != 1: raise ValueError(live)
        weak = work / 'weak.rt'
        weak.write_text(source.replace(live, '').replace('else { limit - elapsed }', 'else { 0 }'))
        out = work / 'weak.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle proved immediate expiry under the weakened clock contract', digest(out))
        controls=[
            ('renew','else { limit - elapsed }','else { limit }',['elapsed < limit → result ≡ limit - elapsed']),
            ('allow_equal','if elapsed >= limit','if elapsed == limit { return 1; } if elapsed >= limit',['limit ≤ elapsed → result ≡ 0'])]
    elif CRATE=='outbound':
        positive = '    ensures { status ≡ 205 → size ≡ 0 → result ≡ 2 }\n'
        weak = work / 'weak.rt'
        source = SOURCE.read_text()
        if source.count(positive) != 1: raise ValueError(positive)
        before, after = 'if size == 0 { 2 }', 'if size == 0 { 1 }'
        if source.count(before) != 1: raise ValueError(before)
        weak.write_text(source.replace(positive, '').replace(before, after))
        out = work / 'weak.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted omitting the 205 length under the weakened contract', digest(out))
        clause = '    ensures { writing ≡ true → 400 ≤ status → result ≡ 1 }\n'
        body = 'if writing && status >= 400 { 1 } else { 0 }'
        if source.count(clause) != 1 or source.count(body) != 1:
            raise ValueError("missing positive stop obligation")
        weak.write_text(source.replace(clause, '').replace(body, '0'))
        out = work / 'never_stop.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted a never-stop client under the weakened contract', digest(out))
        clause = '    ensures { expired ≡ false → active ≡ true → result ≡ 1 }\n'
        keep = 'else if active { 1 }'
        if source.count(clause) != 1 or source.count(keep) != 1:
            raise ValueError("missing graceful completion clause")
        weak.write_text(source.replace(clause, '').replace(keep, 'else if active { 2 }'))
        out = work / 'abort_active.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted immediate abort under the weakened stop contract', digest(out))
        clause = '    ensures { closing ≡ false → buffered ≡ 0 → result ≡ 1 }\n'
        body = 'if closing || buffered > 0 { 0 } else { 1 }'
        if source.count(clause) != 1 or source.count(body) != 1:
            raise ValueError("missing positive reuse obligation")
        weak.write_text(source.replace(clause, '').replace(body, '0'))
        out = work / 'retire_all.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted always retiring under the weakened client contract', digest(out))
        allow = '    ensures { tunnel ≡ true → allow ≡ true → 200 ≤ status → status ≤ 299 → result ≡ 0 }\n'
        exception = 'else if allow && tunnel && status >= 200 && status < 300 { 0 }'
        if source.count(allow) != 1 or source.count(exception) != 1:
            raise ValueError("missing CONNECT exception")
        weak.write_text(source.replace(allow, '').replace(exception, ''))
        out = work / 'ignore_option.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted ignoring the option under the weakened CONNECT contract', digest(out))
        # Necessity alone permits declining every valid Upgrade.
        grant = ('    ensures { tunnel ≡ false → closing ≡ false → status ≡ 101 → '
                 'nominated ≡ true → summary ≡ 1 → framed ≡ false → result ≡ 1 }\n')
        accept = 'status == 101 && nominated && summary == 1 && !framed { 1 }'
        deny = accept.replace('{ 1 }', '{ 0 }')
        if source.count(grant) != 1 or source.count(accept) != 1:
            raise ValueError("missing positive switch obligation")
        weak.write_text(source.replace(grant, '').replace(accept, deny))
        out = work / 'decline_all_upgrades.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted declining all upgrades under the weakened switch contract', digest(out))
        # The server has already checked the target. Its Host comparison
        # still needs its own obligation, even for an approved destination.
        host = '    ensures { tunnel ≡ true → destination ≡ false → result ≡ 0 }\n'
        match = 'if destination { 1 } else { 0 }'
        if source.count(host) != 1 or source.count(match) != 1:
            raise ValueError("missing server destination obligation")
        weak.write_text(source.replace(host, '').replace(match, '1'))
        out = work / 'ignore_host_weak.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted ignoring a CONNECT Host mismatch under the weakened contract', digest(out))
        # The request is eligible at the head. A streaming handler may
        # still return without consuming the complete encoded body.
        gate = 'if closing { 0 }\n    else if tunnel {\n        if connect { 1 }'
        early = 'if tunnel {\n        if connect { 1 }'
        clause = '    ensures { closing ≡ true → result ≡ 0 }\n'
        prefix, sep, rest = source.partition('pub fn server_ready(')
        if not sep or source.count(gate) != 1 or rest.split('\n{', 1)[0].count(clause) != 1:
            raise ValueError('missing post-upload closure obligation')
        weak.write_text(prefix + sep + rest.replace(clause, '', 1).replace(gate, early))
        out = work / 'ignore_upload_close.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted ignoring close under the weakened handoff contract', digest(out))
        # Erasing the source cursor obligation leaves the other clauses
        # satisfied even though the same failed upload consumes an extra byte.
        probe = 'if chunked && left == 0 { 1 }'
        two = 'if chunked && left == 0 { 2 }'
        cursor = '    ensures { left ≡ 0 → chunked ≡ true → result ≡ 1 }\n'
        if source.count(probe) != 1 or source.count(cursor) != 1:
            raise ValueError("missing cursor obligation")
        weak.write_text(source.replace(cursor, '').replace(probe, two))
        out = work / 'greedy_source.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted reading two bytes at the cap under the weakened contract', digest(out))
        # A close-only server satisfies both prohibitions but also loses
        # every eligible successor, even after a successful drain.
        end = 'if closing || !complete { 1 } else { 0 }'
        useful = '    ensures { closing ≡ false → complete ≡ true → result ≡ 0 }\n'
        if source.count(end) != 1 or source.count(useful) != 1:
            raise ValueError("missing request reuse obligation")
        weak.write_text(source.replace(useful, '').replace(end, '1'))
        out = work / 'always_close.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted always closing under the weakened request contract', digest(out))
        # Single-send reuse would discard an already queued final if it
        # sees any read-ahead. Remove just the positive advance obligation.
        advance = '    ensures { more ≡ true → closing ≡ false → result ≡ 2 }\n'
        branch = 'if closing { 3 } else { 2 }'
        lose = 'if closing || buffered { 3 } else { 2 }'
        if source.count(advance) != 1 or source.count(branch) != 1:
            raise ValueError('missing pipeline advance obligation')
        weak.write_text(source.replace(advance, '').replace(branch, lose))
        out = work / 'drop_queued.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted losing a queued response under the weaker contract', digest(out))
        star = '    ensures { proxy ≡ true → star ≡ true → options ≡ true → result ≡ 3 }\n'
        omit = 'else if star { 3 } else { 2 }'
        keep_star = 'else { 2 }'
        if source.count(star) != 1 or source.count(omit) != 1:
            raise ValueError('missing absolute OPTIONS obligation')
        weak.write_text(source.replace(star, '').replace(omit, keep_star))
        out = work / 'keep_star.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted retaining * under the weakened proxy contract', digest(out))
        # Four prohibitions alone also allow a server that never finishes.
        finish = '    ensures { complete ≡ true → reads ≡ true → writes ≡ true → produced ≡ true → result ≡ 1 }\n'
        ready = 'if complete && reads && writes && produced { 1 }'
        if source.count(finish) != 1 or source.count(ready) != 1:
            raise ValueError('missing duplex completion obligation')
        weak.write_text(source.replace(finish, '').replace(ready, ready.replace('{ 1 }', '{ 0 }')))
        out = work / 'never_finish_duplex.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted never finishing a duplex reply under the weaker contract', digest(out))
        controls=[
            ('finish_unread_upload', ready, 'if reads && writes && produced { 1 }', ['complete ≡ false → result ≡ 0']),
            ('finish_failed_producer', ready, 'if complete && reads && writes { 1 }', ['produced ≡ false → result ≡ 0']),
            ('never_finish_duplex', ready, ready.replace('{ 1 }', '{ 0 }'), ['produced ≡ true → result ≡ 1']),
            ('keep_star', omit, keep_star, ['star ≡ true → options ≡ true → result ≡ 3']),
            ('drop_queued', branch, lose, ['more ≡ true → closing ≡ false → result ≡ 2']),
            ('skip_short', branch, 'if closing { 0 } else { 2 }',
             ['more ≡ true → closing ≡ true → result ≡ 3']),
            ('always_close_request', end, '1', ['closing ≡ false → complete ≡ true → result ≡ 0']),
            ('skip_request_end', end, 'if closing { 1 } else { 0 }', ['complete ≡ false → result ≡ 1']),
            ('greedy_source', probe, two, ['left ≡ 0 → chunked ≡ true → result ≡ 1']),
            ('ignore_upload_close', gate, early, ['closing ≡ true → result ≡ 0']),
            ('ignore_connect_host', match, '1', ['destination ≡ false → result ≡ 0']),
            ('ignore_upgrade_nomination', 'get && nominated && offered', 'get && offered',
             ['tunnel ≡ false → nominated ≡ false → result ≡ 0']),
            ('miss_upgrade_offer', 'get && nominated && offered { 1 }', 'get && nominated && offered { 0 }',
             ['get ≡ true → nominated ≡ true → offered ≡ true → result ≡ 1']),
            ('decline_all_upgrades', accept, deny, ['summary ≡ 1 → framed ≡ false → result ≡ 1']),
            ('accept_advertisement', 'status == 101 && nominated', 'status >= 101 && nominated',
             ['101 < status → result ≡ 0']),
            ('accept_extra_layer', 'summary == 1 && !framed', 'summary >= 1 && !framed',
             ['1 < summary → result ≡ 0']),
            ('ignore_option', exception, '', ['200 ≤ status → status ≤ 299 → result ≡ 0']),
            ('force_option', 'allow && tunnel && status', 'tunnel && status',
             ['closing ≡ true → allow ≡ false → result ≡ 1']),
            ('connect_only_200', 'if status >= 200 && status < 300', 'if status == 200',
             ['200 ≤ status → status ≤ 299 → result ≡ 1']),
            ('ignore_close','closing || buffered > 0','buffered > 0',
             ['closing ≡ true → result ≡ 0']),
            ('one_extra','closing || buffered > 0','closing || buffered > 1',
             ['0 < buffered → result ≡ 0']),
            ('never_reuse',body,'0',
             ['closing ≡ false → buffered ≡ 0 → result ≡ 1']),
            ('abort_active',keep,'else if active { 2 }',
             ['expired ≡ false → active ≡ true → result ≡ 1']),
            ('ignore_expiry','if expired { 2 }','if expired { 1 }',
             ['expired ≡ true → result ≡ 2']),
            ('reject_exact_segment','if count > left { 0 }','if count >= left { 0 }',
             ['count ≤ left → result ≡ 1']),
            ('send_oversized_segment','if count > left { 0 }','if count > left { 1 }',
             ['left < count → result ≡ 0']),
            ('release_on_hint','else if status == 100 { 1 }','else if status == 100 || status == 103 { 1 }',
             ['102 ≤ status → status < 200 → 0 < remaining → result ≡ 0']),
            ('reject_final_at_limit','else if status >= 200 { 2 }','else if status >= 200 && remaining > 0 { 2 }',
             ['200 ≤ status → status ≤ 599 → result ≡ 2']),
            ('miss_first_error','writing && status >= 400','writing && status > 400',
             ['writing ≡ true → 400 ≤ status → result ≡ 1']),
            ('stop_on_success','writing && status >= 400','writing && status >= 200',
             ['status < 400 → result ≡ 0']),
            ('ignore_te_nomination','plan == 3 && nominated && willing','plan == 3 && willing',
             ['nominated ≡ false → result ≡ 0']),
            ('send_on_length_only','plan == 3 && nominated','plan >= 2 && nominated',
             ['plan < 3 → result ≡ 0']),
            ('omit_space','8192 - 2','8192 - 1',
             ['8190 - name < value → result ≡ 0']),
            ('refuse_full_line','value > PAIR_BYTES','value >= PAIR_BYTES',
             ['value ≤ 8190 - name → result ≡ 1']),
            ('forget_close','MAX_FIELDS - 3','MAX_FIELDS - 2',
             ['close ≡ true → length ≡ true → result ≡ 97']),
            ('waste_slot','MAX_FIELDS - 1','MAX_FIELDS - 2',
             ['close ≡ false → length ≡ false → result ≡ 99']),
            ('omit_205_length',before,after,['status ≡ 205 → size ≡ 0 → result ≡ 2']),
            ('send_on_head','else if head {','else if !head {',['status < 204 → head ≡ true → result ≡ 2'])]
    elif CRATE=='reset':
        # Removing the positive clause lets a reader reject every 205.
        positive='    ensures { size ≡ 0 → result ≡ 1 }\n'
        weak=work/'weak.rt'
        weak.write_text(SOURCE.read_text().replace(positive,'').replace(' && size > 0',''))
        out=work/'weak.theorem'
        p=theorem(weak,out)
        if p.returncode or not out.exists(): raise RuntimeError(p.stdout+p.stderr)
        print('Rattle proved rejecting all 205 responses under the weakened contract',digest(out))
        controls=[
            ('allow_one','size > 0','size > 1',['status ≡ 205 → 0 < size → result ≡ 0']),
            ('omit_empty',' && size > 0','',['size ≡ 0 → result ≡ 1'])]
    elif CRATE=='upgrade':
        source = SOURCE.read_text()
        exact = '    ensures { used < 16 → result ≡ used + 1 }\n'
        update = 'if used < 16 { used + 1 }'
        if source.count(exact) != 1 or source.count(update) != 1:
            raise ValueError('Missing Upgrade quota contract')
        weak = work / 'weak.rt'
        weak.write_text(source.replace(exact, '').replace(update, 'if used < 16 { 1 }'))
        out = work / 'weak.theorem'
        p = theorem(weak, out)
        if p.returncode or not out.exists():
            raise RuntimeError(p.stdout + p.stderr)
        print('Rattle accepted charging every empty item as the first under the weak contract', digest(out))
        controls=[
            ('reset_counter', update, 'if used < 16 { 1 }', ['used < 16 → result ≡ used + 1']),
            ('extra_empty', 'if used < 16', 'if used <= 16', ['16 ≤ used → result ≡ 0']),
            ('duplicate_selection', 'state == 0 {', 'state <= 1 {', ['state ≡ 1 → result ≡ 3']),
            ('miss_after_other', 'state == 2 && !hit', 'state == 2', ['hit ≡ true → result ≡ 3'])]
    elif CRATE=='chain':
        controls=[
            ('forget','state >= 4','state > 4',['4 ≤ state → result ≡ 4']),
            ('nonfinal','state < 2 {','state < 3 {',['chunked ≡ false → result ≡ 3','chunked ≡ true → result ≡ 4'])]
    elif CRATE=='framing':
        controls=[
            ('missing_slot','if extra < 98 {','if extra <= 98 {',['length ≡ true → result ≡ 0']),
            ('wasted_slot','else if extra <= 98 {','else if extra < 98 {',['length ≡ false → result ≡ 1']),
            ('ambiguous_length','if te == 0 { 1 } else { 5 }','if te == 0 { 1 } else { 1 }',['0 < cl → result ≡ 5']),
            ('until_eof','else if role == 1 {','else if role == 0 {',['role ≡ 0 → te ≡ 0 → cl ≡ 0 → result ≡ 0'])]
    elif CRATE=='lines':
        controls=[
            ('wrong_lf','octet == 10','octet == 13',['octet ≡ 10 → result ≡ 3']),
            ('allow_del','octet != 127','octet != 126',['octet ≡ 127 → result ≡ 0'])]
    else:
        weaker=work/"weaker.rt"
        hint="    ensures { seen < 16 → 102 ≤ status → status < 200 → result ≡ 0 }\n"
        assert SOURCE.read_text().count(hint)==1
        weaker.write_text(SOURCE.read_text().replace(hint,""))
        proof=work/"weaker.theorem"
        p=theorem(weaker,proof)
        if p.returncode or not proof.exists(): raise RuntimeError(p.stdout+p.stderr)
        print("Rattle also proved the weaker contract without the hint clause",digest(proof))
        controls=[
            ('late','seen >= MAX_INTERIM','seen > MAX_INTERIM',['result ≡ 1 → seen < 16','16 ≤ seen → result ≡ 2']),
            ('repeat','if sent { 0 }','if sent { 1 }',['result ≡ 1 → sent ≡ false','sent ≡ true → result ≡ 0'])]
    for name,old,new,failed in controls:
        changed=work/(name+'.rt')
        original=SOURCE.read_text()
        assert original.count(old)==1
        changed.write_text(original.replace(old,new))
        result=work/(name+'.theorem')
        p=theorem(changed,result)
        goals=[s.strip() for s in (p.stdout+p.stderr).splitlines() if s.strip().startswith('goal ')]
        if p.returncode!=1 or result.exists() or not all(any(prop in line for line in goals) for prop in failed):
            raise RuntimeError(p.stdout+p.stderr)
        print('Rattle rejected',name,'with no theorem')
        for g in goals: print(g.split(' where ')[0])

args=[a for a in sys.argv[1:] if a not in {'--' + name for name in crates}]
base=Path(args[0]).resolve() if args else (ROOT/'src/rattle/bazel-out').resolve().parent
with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp: run(Path(tmp),base)
