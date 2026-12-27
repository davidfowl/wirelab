"""Audit the Bazel action graph only. No invocation here proves or compiles code."""
from pathlib import Path
import argparse
import json
import os
import shutil
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
PROJECT=ROOT/'src/rattle'

def query(project):
    return json.loads(subprocess.check_output([
        'bazel','--output_user_root='+os.environ['XDG_CACHE_HOME']+'/bazel','--batch',
        'aquery','--output=jsonproto','--include_artifacts=true',':wire + :hello + :activation + :store + :client_example + :handler_checks + :duplex_progress + //declaration:declaration + //outbound:outbound + :http11 + //grant:grant + //lines:lines + //framing:framing + //chain:chain + //upgrade:upgrade + //reset:reset + //clock:clock'],cwd=project))

def require(ok,message):
    if not ok: raise ValueError(message)

def audit(graph,project):
    [target]=[t['id'] for t in graph['targets'] if t['label']=='//:wire']
    def action(name,owner=target):
        found=[a for a in graph['actions'] if a['targetId']==owner and a['mnemonic']==name]
        require(len(found)==1,'Expected one '+name)
        return found[0]
    theorem=action('RattleTheorem')
    verdict=action('RattleVerdict')
    publish=action('RattlePublish')
    fragments={x['id']:x for x in graph['pathFragments']}
    def path(i):
        parts=[]
        while i:
            row=fragments[i]
            parts.append(row['label'])
            i=row.get('parentId')
        return '/'.join(reversed(parts))
    files={x['id']:path(x['pathFragmentId']) for x in graph['artifacts']}
    sets={x['id']:x for x in graph['depSetOfFiles']}
    def inputs(a):
        result=set()
        pending=list(a.get('inputDepSetIds',[]))
        seen=set()
        while pending:
            i=pending.pop()
            if i in seen: continue
            seen.add(i)
            dep=sets[i]
            result.update(files[j] for j in dep.get('directArtifactIds',[]))
            pending.extend(dep.get('transitiveDepSetIds',[]))
        return result
    def output(a,suffix):
        [file]=[files[i] for i in a['outputIds'] if files[i].endswith('/'+suffix)]
        return file
    for a,name in ((theorem,'theorem'),(verdict,'verdict')):
        args=a['arguments']
        require(args[1:4]==[name,'--crate-name','wire'],'Wrong crate or step')
        require(not {'--axiom','--unproved','--trial'}.intersection(args),'Unexpected proof option')
    sources={p.relative_to(project).as_posix() for p in (project/'src').rglob('*') if p.suffix in ('.rs','.rt')}
    sources.remove('src/shutdown/linux.rs')
    require('src/shutdown/linux.rs' not in inputs(theorem),'Compatibility listener included')
    args=theorem['arguments']
    require(('--feature','wire/contracts') in zip(args,args[1:]),'Missing native feature')
    for crate,compat in [('clock',None),('declaration',None),('outbound',None),('reset',None),('grant','src/gate.rs'),('lines','src/line_table.rs'),('framing',None),('chain','src/coding_table.rs'),('upgrade','src/upgrade_table.rs')]:
        if compat:
            sources.remove(compat)
            require(compat not in inputs(theorem),'Compatibility source reachable '+compat)
        [owner]=[t['id'] for t in graph['targets'] if t['label']==f'//{crate}:{crate}']
        contract=action('RattleContracts',owner)
        proof=action('RattleTheorem',owner)
        typing=action('RattleTyping',owner)
        for a in (contract,proof,typing):
            require(not {'--axiom','--unproved','--trial'}.intersection(a['arguments']),'Unexpected option '+crate)
        require({crate+'/src/lib.rt',crate+'/proofs/Lib.antt'}<=inputs(proof),'Missing native inputs '+crate)
        for producer,extension,consumer in [(contract,'contracts',theorem),
                                            (proof,'theorem',typing),
                                            (typing,'typing',verdict)]:
            artifact=output(producer,f'{crate}/{crate}.{extension}')
            require(artifact in inputs(consumer) and artifact in consumer['arguments'],'Detached '+artifact)
        print(crate,'contracts reach wire theorem and typed library reaches verdict')
    require('src/main.rs' in sources and theorem['arguments'][-1]=='src/main.rs','Wrong entry point')
    require(sources<=inputs(theorem),'Missing theorem input')
    checked=output(theorem,'wire.theorem')
    binary=output(verdict,'wire.verdict')
    require(checked in inputs(verdict) and checked in verdict['arguments'],'Detached theorem')
    require(binary in inputs(publish) and publish['arguments'][-2:]==[binary,output(publish,'wire')],'Detached verdict')
    # The example consumes the public library. A proved fixture alone
    # cannot establish that its clock contract reaches this executable.
    def stage(label, name):
        [owner] = [t['id'] for t in graph['targets'] if t['label'] == label]
        return action('Rattle' + name, owner)

    outbound = stage('//outbound:outbound', 'Theorem')
    require({'outbound/src/lib.rt', 'outbound/proofs/Lib.antt'} <= inputs(outbound),
            'Missing native response contract or proof')
    for step in (outbound, stage('//outbound:outbound', 'Contracts'), stage('//outbound:outbound', 'Typing')):
        require(not {'--axiom', '--unproved', '--trial'}.intersection(step['arguments']),
                'Unexpected proof option for outbound')
    declaration = stage('//declaration:declaration', 'Theorem')
    require({'declaration/src/lib.rt', 'declaration/proofs/Lib.antt'} <= inputs(declaration),
            'Missing native declaration contract or proof')
    for step in (declaration, stage('//declaration:declaration', 'Contracts'), stage('//declaration:declaration', 'Typing')):
        require(not {'--axiom', '--unproved', '--trial'}.intersection(step['arguments']),
                'Unexpected proof option for declaration')
    library = stage('//:http11', 'Theorem')
    require("proofs/Lib.antt" in inputs(library), "Missing native listener proof")
    require({'src/lib.rs', 'src/outcomes.rs', 'src/phase.rs', 'src/duplex.rs', 'src/connection.rs', 'src/shutdown.rs', 'src/server_handoff.rs'} <= inputs(library), 'Missing shared library reader')
    require('src/message.rs' in inputs(library) and 'src/upgrade_table.rs' not in inputs(library),
            'Expected the native Upgrade reader')
    require('src/shutdown/linux.rs' not in inputs(library),'Compatibility listener included in library')
    fixture = {'src/main.rs', 'src/fixture.rs', 'src/fixture_server.rs'}
    require('fixture/proofs/Lib.antt' in inputs(theorem) and
            'Lib.antt=fixture/proofs/Lib.antt' in theorem['arguments'], 'Missing wire session proof')
    require(fixture <= inputs(theorem), 'Missing fixture application or adapter in wire')
    require(not fixture.intersection(inputs(library)), 'Fixture included in the public library')
    require('http11/contracts' in library['arguments'], 'Library compiled without contracts')
    for name, source in (('hello', 'examples/hello.rs'), ('store', 'examples/store.rs'),
                         ('activation', 'checks/activation.rs'), ('duplex_progress', 'checks/duplex_progress.rs'),
                         ('client_example', 'examples/client_example.rs'), ('handler_checks', 'checks/handler.rs')):
        example = stage('//:' + name, 'Theorem')
        linked = stage('//:' + name, 'Verdict')
        published = stage('//:' + name, 'Publish')
        require(source in inputs(example), 'Missing application ' + name)
        if name == 'handler_checks':
            require({'checks/shutdown.rs', 'checks/outcomes.rs', 'checks/eof.rs', 'checks/window.rs', 'checks/handoff.rs', 'checks/server_handoff.rs'} <= inputs(example), 'Missing library adapters')
        for step in (library, example, linked):
            require(not {'--axiom','--unproved','--trial'}.intersection(step['arguments']), 'Unexpected option ' + name)
        for producer, suffix, consumer in [
            (stage('//outbound:outbound', 'Contracts'), 'outbound/outbound.contracts', library),
            (outbound, 'outbound/outbound.theorem', stage('//outbound:outbound', 'Typing')),
            (stage('//outbound:outbound', 'Typing'), 'outbound/outbound.typing', linked),
            (stage('//declaration:declaration', 'Contracts'), 'declaration/declaration.contracts', library),
            (declaration, 'declaration/declaration.theorem', stage('//declaration:declaration', 'Typing')),
            (stage('//declaration:declaration', 'Typing'), 'declaration/declaration.typing', linked),
            (stage('//upgrade:upgrade', 'Contracts'), 'upgrade/upgrade.contracts', library),
            (stage('//upgrade:upgrade', 'Typing'), 'upgrade/upgrade.typing', linked),
            (stage('//clock:clock', 'Contracts'), 'clock/clock.contracts', library),
            (stage('//clock:clock', 'Typing'), 'clock/clock.typing', linked),
            (library, 'http11.theorem', stage('//:http11', 'Typing')),
            (stage('//:http11', 'Contracts'), 'http11.contracts', example),
            (stage('//:http11', 'Typing'), 'http11.typing', linked),
            (example, name + '.theorem', linked),
            (linked, name + '.verdict', published),
        ]:
            artifact = output(producer, suffix)
            require(artifact in inputs(consumer) and artifact in consumer['arguments'], 'Detached ' + artifact)
        require(published['arguments'][-1] == output(published, name), 'Wrong example executable')
        print(f'Upgrade, clock and response contracts reach http11 and typed libraries reach {name}.verdict')
    print(len(sources),'source files declared for wire.theorem, consumed by wire.verdict, published as wire')
    print('Bazel graph only. No compiler execution or proof result.')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control',action='store_true')
    args=parser.parse_args()
    audit(query(PROJECT),PROJECT)
    if not args.control: return
    with tempfile.TemporaryDirectory(dir=ROOT.parent/'scratch') as tmp:
        work=Path(tmp)/'rattle'
        work.mkdir()
        shutil.copytree(PROJECT/'src',work/'src')
        shutil.copytree(PROJECT/'proofs',work/'proofs')
        shutil.copytree(PROJECT/'examples',work/'examples')
        shutil.copytree(PROJECT/'checks',work/'checks')
        for crate in ('fixture','grant','lines','framing','chain','upgrade','reset','clock','outbound','declaration'): shutil.copytree(PROJECT/crate,work/crate)
        for name in ('.bazelversion','MODULE.bazel','MODULE.bazel.lock'):
            shutil.copy(PROJECT/name,work)
        src=(PROJECT/'BUILD.bazel').read_text()
        marker='name = "wire",\n    proved = True'
        require(src.count(marker)==1,'Unexpected build declaration')
        (work/'BUILD.bazel').write_text(src.replace(marker, marker.replace('True','False')))
        graph=query(work)
        try: audit(graph,work)
        except ValueError as e:
            if str(e)!='Expected one RattleTheorem': raise
            print('Rejected a separate unproved build plan without the theorem step')
        else: raise AssertionError('Accepted an unproved build plan')

if __name__=='__main__': main()
