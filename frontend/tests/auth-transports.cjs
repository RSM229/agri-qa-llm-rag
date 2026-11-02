const assert=require('node:assert/strict'), fs=require('node:fs'), path=require('node:path'), ts=require('typescript');
function load(file, dependencies, globals={}) {
 const module={exports:{}};
 const js=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src',file),'utf8').replaceAll('import.meta.env','({})'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText;
 new Function('require','module','exports',...Object.keys(globals),js)(dependencies,module,module.exports,...Object.values(globals)); return module.exports;
}
let before,onError; const timers=[];
const store={token:'A',sessionVersion:0,invalidateSession(token){if(!token||token!==this.token)return false;this.token=null;this.sessionVersion++;return true;}};
const window={location:{protocol:'https:',hostname:'example.test',href:''}};
const client={interceptors:{request:{use(fn){before=fn;}},response:{use(_,fn){onError=fn;}}}};
const request=load('api/request.ts',name=>name==='axios'?{default:{create:()=>client}}:name==='@/stores/auth'?{useAuthStore:()=>store}:{ElMessage:{error(){}}},{window,setTimeout:fn=>timers.push(fn)});
(async()=>{
 const login=before({url:'/auth/login',headers:{}}); assert.equal(login.headers.Authorization,undefined);
 await assert.rejects(onError({response:{status:401,data:{}},config:login})); assert.equal(store.token,'A');
 const old=before({headers:{}}); assert.equal(old.headers.Authorization,'Bearer A'); store.token='B'; store.sessionVersion++;
 await assert.rejects(onError({response:{status:401,data:{}},config:old})); assert.equal(store.token,'B');
 const current=before({headers:{}}); await assert.rejects(onError({response:{status:401,data:{}},config:current})); assert.equal(store.token,null);
 store.token='C'; store.sessionVersion++; timers.forEach(fn=>fn()); assert.equal(window.location.href,'');
 const explicit=before({headers:{Authorization:'Bearer OLD'}}); assert.equal(explicit.headers.Authorization,'Bearer OLD');
 window.location.protocol='http:'; assert.throws(()=>before({headers:{}}),/HTTPS/); window.location.hostname='127.0.0.1'; before({headers:{}});
 window.location.protocol='https:'; store.token='STREAM';
 const api=load('api/index.ts',name=>name==='@/stores/auth'?{useAuthStore:()=>store}:{...request,default:client},{fetch:async()=>new Response('{}',{status:401})});
 await assert.rejects(async()=>{for await(const event of api.chatApi.streamChat({session_id:'x',content:'hi'})){}},/401/);
 assert.equal(store.token,null);
 console.log('PASS Axios and stream session-matched 401, safe redirect, explicit revoke header and HTTPS guard');
})().catch(error=>{console.error(error);process.exitCode=1;});
