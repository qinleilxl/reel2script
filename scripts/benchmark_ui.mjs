// Deterministic synthetic interval benchmark. No browser/model/storage/network calls.
import { createRequire } from 'node:module';
import { performance } from 'node:perf_hooks';
import fs from 'node:fs';
import path from 'node:path';
const root=path.resolve(import.meta.dirname,'..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const ts=require('typescript');
const code=ts.transpileModule(fs.readFileSync(path.join(root,'apps/web/src/lib/interval-index.ts'),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const { intervalIndex }=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const rows=Array.from({length:10000},(_,i)=>({id:String(i),start_ms:i*100,end_ms:i*100+280}));
const queries=Array.from({length:10000},(_,i)=>(i*911)%1000000);
function measure(fn){const start=performance.now();let total=0;for(const ms of queries)total+=fn(ms).length;return {elapsed_ms:performance.now()-start,total_matches:total};}
const full=measure(ms=>rows.filter(r=>r.start_ms<=ms&&ms<r.end_ms).map(r=>r.id));
const index=intervalIndex(rows),indexed=measure(index);
for(let i=0;i<queries.length;i+=31){const ms=queries[i];if(JSON.stringify(index(ms))!==JSON.stringify(rows.filter(r=>r.start_ms<=ms&&ms<r.end_ms).map(r=>r.id)))throw new Error('Index mismatch');}
if(full.total_matches!==indexed.total_matches)throw new Error('Count mismatch');
const report={synthetic:true,segments:rows.length,queries:queries.length,baseline:full,indexed,note:'Single local CPU benchmark; not browser FPS, real transcript performance or an SLA.'};
const file=path.join(root,'var/optimization-2026-10-21/interval-benchmark.private.json');fs.mkdirSync(path.dirname(file),{recursive:true});fs.writeFileSync(file,JSON.stringify(report,null,2));console.log(JSON.stringify(report));
