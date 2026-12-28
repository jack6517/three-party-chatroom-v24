const $=id=>document.getElementById(id);
const params=new URLSearchParams(location.search);
const tabId=Number(params.get('tab')),original=params.get('url');
const owner=crypto.randomUUID();
let active=false,controller=null,port='',token='',pending=null,loop=null;
function status(s){$('status').textContent=s;}
const reasonText={DRAFT:'原会话有未发送草稿',GENERATING:'原会话仍在生成',IDLE_MISSING:'未找到空闲标志（听写按钮）',IDLE_AMBIGUOUS:'空闲标志不唯一',EDITOR_MISSING:'找不到原会话输入框',EDITOR_AMBIGUOUS:'原会话输入框不唯一',TAB_CHANGED:'原会话标签已改变',FOCUS:'不能确认输入框焦点'};
function labelReason(s){return reasonText[s]||s;}
function validUrl(){try{const u=new URL(original);return u.origin==='https://chatgpt.com'&&u.href===u.origin+u.pathname&&/(?:^|\/)c\/[^/]+\/?$/.test(u.pathname)&&Number.isSafeInteger(tabId)&&tabId>=0;}catch{return false;}}
async function target(){
  const t=await chrome.tabs.get(tabId);
  if(!t.url)throw Error('原会话授权已失效，请回到原会话重新绑定。');
  const u=new URL(t.url);
  if(u.origin+u.pathname!==original)throw Error('原会话标签已切换，停止接入。');
  return t;
}
async function api(route,data={},signal=controller?.signal){
  const r=await fetch('http://127.0.0.1:'+port+'/edge/'+route,{method:'POST',credentials:'omit',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify({token,owner,url:original,...data}),signal});
  let j=await r.json();
  if(!r.ok)throw Error(j.error||'本地接入失败');
  return j;
}
async function ui(mode,text='',deadline=0){
  await target();
  if(mode==='send'&&!active)return 'uncertain';
  const [r]=await chrome.scripting.executeScript({target:{tabId},func:edgeAction,args:[mode,original,text,deadline]});
  return r.result;
}
async function finish(job,result,detail=''){
  const reason=Object.hasOwn(reasonText,detail)?detail:'';
  try{await api('finish',{nonce:job.nonce,result,reason},null);}catch{}
  pending=null;
}
async function handle(job){
  pending=job;let result='failed',prepared=false,attempted=false,detail='';
  try{
    if(!active){result='canceled';return;}
    const first=await ui('prepare',job.instruction);
    if(first!=='prepared'){[result,detail='']=String(first).split(':');if(!['busy','uncertain','failed'].includes(result))result='failed';return;}
    prepared=true;
    if(!active){result=await ui('cleanup',job.instruction);return;}
    const grant=await api('permit',{nonce:job.nonce});
    if(!active||!grant.permit){result=await ui('cleanup',job.instruction);detail='本轮发送授权未通过，未点击发送';return;}
    // Nothing asynchronous other than checking the bound tab and executing the already granted action.
    attempted=true;
    [result,detail='']=String(await ui('send',job.instruction,Date.now()+1500)).split(':');
    if(result!=='sent')result='uncertain';
  }catch(e){
    detail=attempted?'发送阶段异常':prepared?'草稿已准备，授权阶段异常':'接入阶段异常';
    if(prepared&&!attempted){try{result=await ui('cleanup',job.instruction);}catch{result='uncertain';}}
    else result=attempted?'uncertain':'failed';
  }finally{
    await finish(job,result,detail);
    status(result==='sent'?'已确认输入框清空或进入生成，等待信箱回信。':result==='busy'?(labelReason(detail)||'原会话未就绪')+'，未发送。':'本轮：'+result+(detail?'；'+labelReason(detail):'')+'。不擅自重发；请核对原会话。');
  }
}
async function run(){
 try{
  while(active){
   await target();
   const data=await api('claim');
   if(!active){if(data.job)await finish(data.job,'canceled');break;}
   if(data.job){await handle(data.job);}
   else if(active)await new Promise(r=>setTimeout(r,1000));
  }
 }catch(e){if(active)status('连接暂停：'+e.message+'。不会自动重发。');}
 finally{active=false;$('connect').disabled=false;$('disconnect').disabled=true;token='';$('code').value='';}
}
$('connect').onclick=async()=>{
 if(active||loop)return;
 const match=$('code').value.trim().match(/^([1-9]\d{0,4}):([A-Za-z0-9_-]{32,100})$/);
 if(!validUrl()||!match||Number(match[1])>65535){status('请选择原会话，并粘贴聊天室内的有效配对码。');return;}
 port=match[1];token=match[2];$('code').value='';controller=new AbortController();$('connect').disabled=true;
 try{
  const check=await ui('probe');if(check!=='ready')throw Error('原会话未就绪：'+(labelReason(String(check).split(':')[1])||'请等待生成结束、清空输入框并保持该网页可用'));
  await api('pair');active=true;$('disconnect').disabled=false;status('已连接，等用户在聊天室发言。');
  loop=run();await loop;
 }catch(e){status('连接未完成：'+e.message);active=false;$('connect').disabled=false;}
 finally{loop=null;token='';}
};
$('disconnect').onclick=()=>{active=false;controller?.abort();$('disconnect').disabled=true;status('正在断开；不再领取新指令。');};
window.addEventListener('pagehide',()=>{active=false;controller?.abort();});
