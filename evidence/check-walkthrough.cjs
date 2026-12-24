// Run from the project root with Playwright installed and Chromium on PATH.
const {chromium} = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const {execFileSync} = require("node:child_process");

(async () => {
  execFileSync("python", ["evidence/check-study.py"],{stdio:"inherit"});
  const recorded=Object.fromEntries(fs.readFileSync('bench/eof/results.log','utf8').split('\n')
    .filter(l=>l.includes(' {"fresh"')).map(l=>[l.split(' ')[0],JSON.parse(l.slice(l.indexOf(' ')+1))]));
  const executablePath = process.env.CHROMIUM || execFileSync("which", ["chromium"], {encoding:"utf8"}).trim();
  const browser = await chromium.launch({executablePath,headless:true});
  try {
    for (const [width,height] of [[1280,720],[390,844]]) {
      const page = await browser.newPage({viewport:{width,height}});
      await page.setContent(fs.readFileSync("walkthrough.html","utf8"));
      assert.equal(await page.evaluate(()=>{const ids=[...document.querySelectorAll("[id]")].map(e=>e.id);return ids.length-new Set(ids).size}),0);
      for (let i=1;i<=54;i++) {
        assert.equal(await page.textContent("#count"), String(i).padStart(2,"0")+" / 54");
        assert.equal(await page.locator("section:visible").count(),1);
        if (i===53) {
          const wire=fs.readFileSync('evidence/reset-wire.log','utf8');
          const proof=fs.readFileSync('evidence/reset-proof.log','utf8');
          assert.equal((wire.match(/two CONNECT transfers/g)||[]).length,3);
          assert.match(proof,/ResetBoundary.preserve/);
          assert.match(proof,/ResetBoundary.wrongRole/);
          assert.match(proof,/Only the changed .NET 11 client published/);
          for(const byte of ['H','0','H']) {
            assert.equal(await page.textContent('#resetMarker mark'),byte);
            assert.equal(await page.textContent('#resetMarker'),'0\\r\\n\\r\\nHTTP/1.1 200 OK…');
            await page.click('#resetToggle');
          }
        }
        if (i===52) {
          const history=fs.readFileSync('evidence/after-final.log','utf8');
          assert.match(history,/Lean checked 52 TLC states, 45 available move sets, 42 byte edges/);
          assert.match(history,/One-way inclusion accepted an empty edge set/);
          assert.match(history,/Changed schedule wait .*'relayed': '1'.*'read': '0'.*'sent': '2'/);
          await page.click('#omitDrain');
          assert.equal(await page.isDisabled('#stepDrain'),true);
          assert.match(await page.textContent('#drainVerdict'),/deadlock/);
          await page.click('#omitDrain');
          for(const counts of ['210','211','221','321','321','322','332','333','333']) {
            assert.equal(await page.textContent('#drainCounts'),counts.split('').join(' · '));
            await page.click('#stepDrain');
          }
          assert.equal(await page.textContent('#drainCounts'),'2 · 1 · 0');
        }
        if (i===51) {
          const log=fs.readFileSync('evidence/pool-tlc.log','utf8');
          assert.match(log,/80 terminal decisions matched/);
          for(const n of [0,1,2,3]) {
            await page.fill('#originTaken',String(n));
            assert.equal(await page.textContent('#poolDecision'),n+' of 3 · '+(n===3?'Eligible for reuse':'Close'));
          }
        }
        if (i===50) {
          const rows=fs.readFileSync('evidence/source-staged.log','utf8').trim().split('\n');
          assert.equal(rows.length,24);
          for (const [key,phase] of [['limit','complete at limit'],['silent','waiting for head'],
                                     ['short','partial response'],['early','full response']]) {
            const matches=rows.filter(line=>line.includes(phase));
            assert.equal(matches.length,6);
            assert.ok(matches.every(line=>line.endsWith(key==='limit'?phase:'closed without terminator')));
            await page.selectOption('#sourceSchedule',key);
            assert.match(await page.textContent('#sourceResult'),key==='limit'?/Success/:/withheld/);
            assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
          }
        }
        if (i===48) {
          const record=fs.readFileSync('evidence/blood-grant.log','utf8');
          for (const [limit,answer] of [[16,'Stop'],[17,'Send']]) {
            const matches=record.matchAll(/upload_limit internal (\w+)\ngate internal (\w+)\nBlood grant thresholds \[(\d+), 100, 102, 200\] table \[1, 0, 2, 0, 0, 2\]/g);
            const result=[...matches].find(m=>Number(m[3])===limit);
            const hash=await page.textContent('#quotaHash');
            assert.ok(hash.includes(result[1].slice(0,12)) && hash.includes(result[2].slice(0,12)));
            assert.equal(await page.textContent('#quotaAnswer'),limit+' · '+answer);
            await page.click('#helperFlip');
          }
        }
        if (i===49) {
          assert.match(await page.textContent('#nextG'),/sees GET/);
          await page.click('#moveG');
          assert.match(await page.textContent('#nextG'),/sees ET/);
          await page.click('#moveG');
          assert.match(await page.textContent('#nextG'),/sees GET/);
        }
        if (i===47) {
          for (const [key,expected] of [['baseline',/Refused before/],['strict',/Proof failed/],
             ['weak',/Proof passed.*101 fields/],['caller',/Method proof passed.*101 fields/]]) {
            await page.selectOption('#slotRun',key);
            assert.match(await page.textContent('#slotWire'),expected);
            assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
          }
        }
        if (i===46) {
          assert.deepEqual(await page.evaluate(()=>eofRecords),recorded);
          assert.match(await page.textContent('#eofResults'),/Go +3 × silent/);
          assert.match(await page.textContent('#eofExplain'),/missing first/);
          await page.fill('#eofCut','4');
          assert.match(await page.textContent('#eofResults'),/Go +3 × 400/);
          await page.selectOption('#eofMode','serial');
          await page.fill('#eofCut','50');
          assert.match(await page.textContent('#eofResults'),/Kestrel +2 × 200, 1 × silent/);
          await page.selectOption('#eofMode','fresh');
          await page.fill('#eofCut','3');
          assert.match(await page.textContent('#eofResults'),/Go +3 × 400/);
          await page.selectOption('#eofMode','pipelined');
        }
        if (i>=43 && i<=45) {
          const [button,field,before,after]=[
            ['orderCheck','orderVerdict',/Pass/,/Content violated/],
            ['advanceGrant','grantEffect',/start sending/,/failure/],
            ['trustNext','trustClaim',/GC/,/verified backend/]
          ][i-43];
          for (const expected of [before,after]) {
            assert.match(await page.textContent('#'+field),expected);
            await page.click('#'+button);
          }
          assert.match(await page.textContent('#'+field),before);
        }
        if (i===2) {
          await page.click("#flip");
          assert.match(await page.textContent("#outcome"),/failed/);
          await page.click("#flip");
        }
        if (i===3) {
          assert.match(await page.textContent("#total"),/reject/);
          await page.fill("#b","3");
          assert.match(await page.textContent("#total"),/accept/);
        }
        if (i===6) {
          for (const [value,hex,outcome] of [[100,"64","proved"],[101,"65","rejected"]]) {
            const text = await page.textContent("#quotaCode");
            assert(text.includes("used < "+value+"u"));
            assert(text.includes("02 1F "+hex+" FE 05 2A"));
            assert((await page.textContent("#quotaResult")).includes(outcome));
            await page.click("#quotaFlip");
          }
        }
        if (i===7) {
          assert.match(await page.textContent("#lengthOutcome"), /Before · 200/);
          await page.click("#lengthFlip");
          assert.match(await page.textContent("#lengthOutcome"), /After · 400 and close/);
          await page.click("#lengthFlip");
        }
        if (i===9) {
          assert.match(await page.textContent("#decision"),/Incomplete/);
          await page.click("#endToggle");
          assert.match(await page.textContent("#decision"),/Complete/);
        }
        if (i===10) {
          for (const [file,unit,scale] of [["before","ms",1000],["after","µs",1]]) {
            const row=fs.readFileSync("bench/"+file+".csv","utf8").split("\n").find(l=>l.startsWith("rustc-compat,1,health,1,")).split(",");
            assert.equal(await page.textContent("#speed"),(Number(row[7])/scale).toFixed(1)+" "+unit+" median");
            assert.equal(await page.textContent("#tailSpeed"),(Number(row[9])/scale).toFixed(1)+" "+unit+" at p99");
            await page.click("#speedFlip");
          }
        }
        if (i===8) {
          const inventory=JSON.parse(fs.readFileSync('evidence/inventory.json','utf8'));
          const index=JSON.parse(fs.readFileSync('evidence/case-index.json','utf8'));
          const supplemental=JSON.parse(fs.readFileSync('evidence/switch-screen.json','utf8'));
          const ids=new Set(fs.readFileSync('evidence/candidates.csv','utf8').trim().split(/\r?\n/).slice(1).map(row=>row.split(',')[0]));
          assert.equal(ids.size,inventory.unique_candidates);
          assert.equal(supplemental.archive_sha256,inventory.sha256);
          for(const uid of Object.keys(supplemental.records)) ids.add(uid);
          const phase=JSON.parse(fs.readFileSync('evidence/phase-screen.json','utf8'));
          assert.equal(phase.archive_sha256,inventory.sha256);
          for(const uid of Object.keys(phase.records)) ids.add(uid);
          const interim=JSON.parse(fs.readFileSync('evidence/interim-screen.json','utf8'));
          assert.equal(interim.archive_sha256,inventory.sha256);
          for(const uid of Object.keys(interim.records)) ids.add(uid);
          for(const uid of Object.keys(index.records)) assert(ids.has(uid));
          const joint=Object.values(index.records).filter(r=>r.component_proof?.cross_language);
          assert.equal(joint.length,8);
          assert.match(await page.textContent('section:visible'),/Eight records link to/);
          const counts=await page.locator('section:visible .grid strong').allTextContents();
          assert.deepEqual(counts,[inventory.published.toLocaleString('en-US'),
            ids.size.toLocaleString('en-US'),String(Object.keys(index.records).length),
            String(Object.values(index.records).filter(r=>r.end_to_end_prevention_proved).length)]);
        }
        if (i===11) {
          assert.equal(await page.textContent("#requestHead"),"Content-Length: 0");
          await page.click("#sourceFlip");
          assert.match(await page.textContent("#requestHead"),/Expect: 100-continue/);
        }
        if (i===12) {
          assert.match(await page.textContent("#metaBytes"),/1,048,576/);
          assert.match(await page.textContent("#metaOutcome"),/^200/);
          await page.click("#metaFlip");
          assert.match(await page.textContent("#metaBytes"),/1,048,577/);
          assert.match(await page.textContent("#metaOutcome"),/^400/);
        }
        if (i===13) {
          assert.match(await page.textContent("#queueResult"),/passes/);
          await page.click("#queueFlip");
          assert.match(await page.textContent("#queueResult"),/fails/);
        }
        if (i===14) {
          assert.equal(await page.textContent("#handoffBytes"),"Delivered · 00 FF");
          await page.click("#handoffFlip");
          assert.equal(await page.textContent("#handoffBytes"),"Delivered · 0A 00 FF");
        }
        if (i===15) {
          assert.equal(await page.textContent("#destination"),"a.test");
          await page.click("#choiceFlip");
          assert.equal(await page.textContent("#destination"),"b.test");
          await page.click("#hostFlip");
          assert.equal(await page.textContent("#destination"),"400 Bad Request");
        }
        if (i===16) {
          assert.match(await page.textContent("#capStatus"),/^501/);
          await page.click("#capFlip");
          assert.match(await page.textContent("#capStatus"),/^100/);
          assert.match(await page.textContent("#capNote"),/instructions/);
          await page.click("#capFlip");
          assert.match(await page.textContent("#capStatus"),/^100/);
          assert.match(await page.textContent("#capNote"),/second path/);
          await page.click("#capFlip");
          assert.match(await page.textContent("#capStatus"),/^100/);
          assert.match(await page.textContent("#capNote"),/argument/);
          await page.click("#capFlip");
          assert.match(await page.textContent("#capStatus"),/^501/);
        }
        if (i===17) {
          assert.equal(await page.textContent("#traceValues"),"None yet");
          await page.click("#sendLF");
          assert.equal(await page.textContent("#traceValues"),"first, second");
          assert.match(await page.textContent("#traceState"),/starts at GET/);
          await page.click("#endInput");
          assert.equal(await page.textContent("#traceValues"),"None");
          assert.match(await page.textContent("#traceState"),/incomplete/);
        }
        if (i===18) {
          for (const text of ["Send X-Trace","Omit X-Trace","400 · Close","400 · Close"]) {
            assert.equal(await page.textContent("#offerResult"),text);
            await page.click("#offerFlip");
          }
          assert.equal(await page.textContent("#offerWire"),"bar, trailers");
        }
        if (i===19) {
          assert.match(await page.textContent("#utcValue"),/01 Mar 2100/);
          await page.click("#leapFlip");
          assert.match(await page.textContent("#utcValue"),/29 Feb 2100/);
          await page.click("#leapFlip");
          assert.equal(await page.textContent("#leapResult"),"Valid date");
        }
        if (i===20) {
          assert.match(await page.textContent("#inviteStatus"),/^417/);
          await page.click("#inviteFlip");
          assert.match(await page.textContent("#inviteStatus"),/^100/);
          await page.click("#inviteFlip");
          assert.match(await page.textContent("#inviteStatus"),/^417/);
        }
        if (i===21) {
          assert.match(await page.textContent("#retryStatus"),/^Two sends/);
          await page.click("#retryFlip");
          assert.match(await page.textContent("#retryStatus"),/^Three sends/);
          await page.click("#retryFlip");
          assert.match(await page.textContent("#retryStatus"),/stop$/);
        }
        if (i===22) {
          assert.match(await page.textContent("#lineVerdict"),/^200/);
          await page.click("#omitCR");
          assert.match(await page.textContent("#lineVerdict"),/^400/);
          await page.click("#lineMutate");
          assert.match(await page.textContent("#lineVerdict"),/^200/);
          assert.match(await page.textContent("#lineReason"),/Lean rejected/);
          await page.click("#omitCR");
          assert.match(await page.textContent("#lineVerdict"),/^200/);
          await page.click("#lineMutate");
        }
        if (i===23) {
          for (const [v,status] of [['1.2','200 OK'],['2.0','505'],['1.02','400'],['1.0','400']]) {
            assert.equal(await page.textContent('#receiveVer'),'HTTP/'+v);
            assert.equal(await page.textContent('#verResult'),'HTTP/1.1 '+status);
            await page.click('#changeVer');
          }
        }
        if (i===24) {
          assert.equal(await page.textContent('#allowedText'),'Allow: GET, HEAD, OPTIONS');
          await page.click('#allowFlip');
          assert.match(await page.textContent('#allowedText'),/POST/);
          assert.match(await page.textContent('#allowProof'),/Lean rejects/);
          await page.click('#allowFlip');
          assert.match(await page.textContent('#allowProof'),/Both checks pass/);
        }
        if (i===37) {
          for(let n=0;n<=8;n++) {
            await page.fill('#slashes',String(n));
            assert.equal((await page.textContent('#quoteLine')).split('\\').length-1,n);
            assert.equal(await page.textContent('#quoteResult'),n%2?'Incomplete · reject the line':'Complete · read 3 bytes');
          }
        }
        if (i===41) {
          for(const [reason,status] of [['repeated','400'],['boundary','501'],['nonfinal','400']]){
            for(const lines of [2,1]){
              assert.equal((await page.textContent('#codingWire')).split('\n').length,lines);
              assert.ok((await page.textContent('#codingDecision')).includes(reason));
              assert.ok((await page.textContent('#codingReply')).startsWith(status));
              await page.click('#mergeFields');
            }
            await page.click('#changeCoding');
          }
        }
        if (i===42) {
          for(const total of ['8,194','8,193']){
            assert.ok((await page.textContent('#lateOutcome')).startsWith(total));
            await page.click('#lateFlip');
          }
        }
        if (i===40) {
          const seen=new Set();
          for(let k=0;k<6;k++) {
            await page.selectOption('#sourcePick',String(k));
            const url=await page.getAttribute('#sourceLink','href');
            assert.match(url,/github[.]com.*[/]blob[/][0-9a-f]{40}[/].+#L[0-9]+-L[0-9]+$/);
            seen.add(url);
            const proof=await page.textContent('#sourceProof');
            assert.match(proof,/^[A-Za-z]+[.][A-Za-z]+$/);
            const [mod,name]=proof.split('.');
            const path=await page.getAttribute('#sourceProof','href');
            assert.equal(path,'lean/'+mod+'.lean');
            const src=fs.readFileSync(path,'utf8');
            assert.ok(src.includes('namespace '+mod+'\n') && src.includes('theorem '+name+' '),proof);
            for(const id of ['Question','Finding','Rule','Scope']) assert.ok((await page.textContent('#source'+id)).length>35);
            assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
          }
          assert.equal(seen.size,6);
        }
        if (i===39) {
          assert.equal(await page.textContent('#hintAllowed'),'Allowed · wait');
          await page.click('#hintToggle');
          assert.match(await page.textContent('#hintChecked'),/9 clauses/);
          assert.equal(await page.textContent('#hintAllowed'),'Allowed · wait or stop');
          await page.click('#hintToggle');
          assert.match(await page.textContent('#hintChecked'),/10 clauses/);
          assert.equal(await page.textContent('#hintAllowed'),'Allowed · wait');
        }
        if (i===38) {
          assert.match(await page.textContent('#grantGuard'),/>=/);
          await page.click('#grantMutate');
          assert.equal(await page.textContent('#grantVerdict'),'Two obligations failed');
          assert.match(await page.textContent('#grantGuard'),/> MAX/);
          await page.click('#grantMutate');
          assert.equal(await page.textContent('#grantVerdict'),'All ten clauses checked');
        }
        if (i===36) {
          assert.match(await page.textContent('#cutPayload'),/^26 of 26/);
          assert.equal(await page.textContent('#cutEcho'),'400 · close');
          await page.fill('#cutInput','47');
          assert.equal(await page.textContent('#cutStream'),'Send final chunk · reuse');
          await page.fill('#cutInput','0');
          assert.match(await page.textContent('#cutPayload'),/^0 of 26/);
          await page.fill('#cutInput','18');
          assert.match(await page.textContent('#cutPayload'),/^9 of 26/);
          assert.equal(await page.textContent('#cutStream'),'Close without a final chunk');
        }
        if (i===35) {
          assert.match(await page.textContent('#grantNew'),/^0 bytes sent · failure/);
          await page.click('#grantFlip');
          assert.match(await page.textContent('#grantSequence'),/^15/);
          assert.equal(await page.textContent('#grantNew'),'6 bytes sent · success');
          await page.click('#grantFlip');
          assert.equal(await page.textContent('#grantOld'),'6 bytes sent · failure');
          assert.equal(await page.textContent('#grantNew'),'0 bytes sent · failure');
        }
        if (i===34) {
          assert.match(await page.textContent('#closeBytes'),/^0 bytes/);
          await page.click('#closeFlip');
          assert.equal(await page.textContent('#interimOption'),'');
          assert.match(await page.textContent('#closeBytes'),/^6 payload/);
          await page.click('#closeFlip');
          assert.match(await page.textContent('#closeBytes'),/^0 bytes/);
        }
        if (i===33) {
          for (const status of ['200','304']) {
            assert.equal(await page.textContent('#dispatchOutput'),status+' 5\nHTTP/');
            assert.equal(await page.textContent('#dispatchTail'),'…');
            await page.click('#dispatchFinish');
            assert.match(await page.textContent('#dispatchOriginal'),/204 preserved/);
            assert.match(await page.textContent('#dispatchEffect'),/Parse failed/);
            assert.equal(await page.textContent('#dispatchOutput'),status+' 5\nHTTP/');
            assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
            await page.click('#dispatchFinish');
            await page.click('#dispatchCase');
          }
        }
        if (i===32) {
          assert.equal(await page.textContent('#intentResult'),'Handoff refused');
          for (const [id,expected] of [['intentFlip','Stay with HTTP'],['codeFlip','Reject unsolicited switch'],
                                      ['intentFlip','Switch protocols'],['codeFlip','Handoff refused']]) {
            await page.click('#'+id);
            assert.equal(await page.textContent('#intentResult'),expected);
            assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
          }
        }
        if (i===31) {
          assert.equal(await page.textContent('#layerResult'),'Client refuses');
          await page.click('#layerFlip');
          assert.equal(await page.textContent('#extraLayer'),'');
          assert.equal(await page.textContent('#layerResult'),'Client accepts');
          await page.click('#layerFlip');
          assert.equal(await page.textContent('#layerResult'),'Client refuses');
        }
        if (i===30) {
          assert.equal(await page.textContent('#tunnelStatus'),'403 Forbidden');
          await page.click('#tunnelFlip');
          assert.equal(await page.textContent('#tunnelHost'),'');
          assert.equal(await page.textContent('#tunnelStatus'),'400 Bad Request');
          await page.click('#tunnelFlip');
          assert.equal(await page.textContent('#tunnelStatus'),'403 Forbidden');
        }
        if (i===29) {
          const result=()=>page.textContent('#literalResult');
          assert.equal(await result(),'400 Bad Request');
          await page.click('#cellFlip');
          assert.equal(await result(),'200 OK');
          assert.match(await page.textContent('#cellState'),/Lean rejects/);
          await page.click('#literalFlip');
          assert.match(await page.textContent('#literalInput'),/v1\.A/);
          assert.equal(await result(),'200 OK');
          await page.click('#cellFlip');
          assert.equal(await result(),'200 OK');
          await page.click('#literalFlip');
          assert.equal(await result(),'400 Bad Request');
        }
        if (i===28) {
          const output=()=>page.textContent('#deliveryOutput');
          assert.equal(await output(),'Withhold output');
          await page.click('#finishRange');
          assert.equal(await output(),'206 2 1-2');
          await page.click('#swapRange');
          assert.equal(await output(),'206 2 2-1');
          assert.match(await page.textContent('#deliveryWhy'),/Lean rejects/);
          await page.click('#finishRange');
          assert.equal(await output(),'Withhold output');
          await page.click('#swapRange');
        }
        if (i===27) {
          assert.equal(await page.textContent('#clipStatus'),'200 OK');
          await page.click('#clipFlip');
          assert.equal(await page.textContent('#clipStatus'),'206 Partial Content');
          assert.match(await page.textContent('#clipRule'),/3 and 3/);
          await page.click('#clipFlip');
          assert.equal(await page.textContent('#clipStatus'),'200 OK');
        }
        if (i===26) {
          assert.equal(await page.textContent('#yearValue'),'2076');
          await page.click('#yearFlip');
          assert.equal(await page.textContent('#yearValue'),'1976');
          assert.match(await page.textContent('#yearInput'),/34:57/);
          await page.click('#yearFlip');
          assert.equal(await page.textContent('#yearValue'),'2076');
        }
        if (i===25) {
          assert.match(await page.textContent('#tagStatus'),/^412/);
          await page.click('#strengthFlip');
          assert.match(await page.textContent('#tagStatus'),/^304/);
          assert.match(await page.textContent('#tagReason'),/Lean rejects/);
          await page.click('#strengthFlip');
          assert.match(await page.textContent('#tagStatus'),/^412/);
        }
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width,"page "+i);
        await page.click("#next");
      }
      assert.equal(await page.textContent("#count"),"01 / 54");
      await page.close();
      console.log(width,height,"passed fifty-four pages, controls and restart");
    }
  } finally { await browser.close(); }
})().catch(e=>{ console.error(e); process.exitCode=1; });
