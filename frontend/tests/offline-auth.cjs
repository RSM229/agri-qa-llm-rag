const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const listeners={}, deleted=[];let online=false, cacheLookups=0;
const context={URL,Response,JSON,Promise,self:{addEventListener:(name,fn)=>listeners[name]=fn,skipWaiting(){},clients:{claim(){}}},
 caches:{open:async()=>({put:async()=>{},addAll:async()=>{}}),match:async()=>{cacheLookups++;return new Response('cached-private')},keys:async()=>['agri-qa-v2','agri-qa-static-v2'],delete:async name=>deleted.push(name)},
 fetch:async()=>{if(!online)throw new Error('offline');return new Response('fresh-login-html')}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../public/sw.js'),'utf8'),context);
async function fetchEvent(request){let result;listeners.fetch({request,respondWith:p=>{result=p;}});return result;}
(async()=>{
 let response=await fetchEvent({method:'GET',url:'https://example.test/api/knowledge/private',headers:new Headers({Authorization:'Bearer A'})});
 assert.equal(response.status,503);assert.equal(cacheLookups,0);
 online=true;response=await fetchEvent({method:'GET',url:'https://example.test/',headers:new Headers(),mode:'navigate'});
 assert.equal(await response.text(),'fresh-login-html');
 let activation;listeners.activate({waitUntil:p=>{activation=p;}});await activation;
 assert.deepEqual(deleted,['agri-qa-v2','agri-qa-static-v2']);
 console.log('PASS private API is never served from offline cache; navigation fetches new login code; old caches removed');
})().catch(error=>{console.error(error);process.exitCode=1;});
