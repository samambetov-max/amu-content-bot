const reply = (data, status=200) => Response.json(data,{status,headers:{"Cache-Control":"no-store"}});
async function wake(env) {
  const res=await fetch("https://api.github.com/repos/samambetov-max/amu-content-bot/actions/workflows/bot.yml/dispatches",{
    method:"POST",headers:{"Authorization":"Bearer "+env.DISPATCH,"User-Agent":"amu-content-webhook","Content-Type":"application/json"},
    body:JSON.stringify({ref:"main"}),signal:AbortSignal.timeout(9000)
  });
  return res.status;
}
export default {
 async fetch(req,env,ctx) {
  const path=new URL(req.url).pathname;
  if(req.method!=="POST")return reply({},405);
  if(path==="/queue" || path==="/wake"){
    if(!env.READ_KEY || req.headers.get("authorization")!=="Bearer "+env.READ_KEY)return reply({},403);
    if(path==="/wake")return reply({status:await wake(env)});
    const {after}=await req.json();
    if(!Number.isSafeInteger(after)||after<0)return reply({},400);
    const [, , rows]=await env.DB.batch([
      env.DB.prepare("UPDATE inbox SET body=NULL WHERE seq<=? AND body IS NOT NULL").bind(after),
      env.DB.prepare("DELETE FROM inbox WHERE body IS NULL AND received<unixepoch()-172800"),
      env.DB.prepare("SELECT seq,body FROM inbox WHERE seq>? AND body IS NOT NULL ORDER BY seq LIMIT 50").bind(after)
    ]);
    return reply(rows.results.map(row=>({seq:row.seq,update:JSON.parse(row.body)})));
  }
  if(path!=="/telegram"||!env.HOOK_KEY||req.headers.get("X-Telegram-Bot-Api-Secret-Token")!==env.HOOK_KEY)return reply({},403);
  const u=await req.json(), q=u.callback_query,m=q?.message||u.message;
  if(!Number.isSafeInteger(u.update_id))return reply({},400);
  const admin=String((q||m)?.from?.id)===env.ADMIN && String(m?.chat?.id)===env.ADMIN && m?.chat?.type==="private";
  if(!admin && !u.message_reaction_count)return reply({});
  const action=q?.data?.split(":")[0];
  const labels={pub:"Нажатие принято. Проверяю черновик…",new:"Запрашиваю другую тему…",own:"Напишите тему одним сообщением в этот чат",rej:"Проверяю отклонение…"};
  if(q && !Object.hasOwn(labels,action))return reply({method:"answerCallbackQuery",callback_query_id:q.id,text:"Кнопка устарела"});
  if(q)q.message={message_id:m.message_id,chat:m.chat};
  if(m && !q && !m.text)return reply({});
  if(u.message?.reply_to_message)u.message.reply_to_message={message_id:u.message.reply_to_message.message_id};
  const saved=await env.DB.prepare("INSERT OR IGNORE INTO inbox(uid,body) VALUES(?,?)").bind(u.update_id,JSON.stringify(u)).run();
  if(saved.meta.changes && admin)ctx.waitUntil(wake(env).catch(()=>0));
  return reply(q?{method:"answerCallbackQuery",callback_query_id:q.id,text:labels[action]}:{});
 }
};
