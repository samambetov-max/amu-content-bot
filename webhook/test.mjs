import worker from './worker.mjs';
import assert from 'node:assert/strict';
let count=0, wakes=0;
globalThis.fetch=async()=>{wakes++;return {status:204}};
const env={HOOK_KEY:"test",ADMIN:"7",DB:{prepare:()=>({bind:()=>({run:async()=>({meta:{changes:count++===0?1:0}})})})}};
const post=(id,key)=>worker.fetch(new Request("https://local/telegram",{method:"POST",headers:{"X-Telegram-Bot-Api-Secret-Token":key},
 body:JSON.stringify({update_id:1,callback_query:{id:"fake",data:"pub:example",from:{id},message:{message_id:8,chat:{id,type:"private"}}}})}),env,{waitUntil:()=>{}});
assert.equal((await post(7,"wrong")).status,403);
await post(8,"test");
assert.equal(count,0);
for(let i=0;i<2;i++){
 const r=await (await post(7,"test")).json();
 assert.equal(r.method,"answerCallbackQuery");
 assert.equal(r.callback_query_id,"fake");
}
assert.equal(wakes,1);
