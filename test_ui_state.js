const vm=require("vm"),fs=require("fs"),assert=require("assert");
class Element{
 constructor(){this.style={};this.classList={toggle(){},add(){},remove(){}};this.children=[];this.textContent="";this.value="";this.disabled=false;this.hidden=false;this.checked=false;this.scrollHeight=100;this.clientHeight=100;this.scrollTop=0;}
 append(...x){this.children.push(...x)} replaceChildren(...x){this.children=x}
 contains(e){return e===this||this.children.includes(e)} focus(){} click(){assert(!this.disabled);this.onclick?.()} close(){} showModal(){}
}
const html=fs.readFileSync("index.html","utf8"),ids=new Map([...html.matchAll(/id="([^"]+)"/g)].map(x=>[x[1],new Element()]));
ids.get("first").value="DSH";const created=[],doc={getElementById(id){return ids.get(id)||created.find(x=>x.id===id)||null},createElement(){const e=new Element();created.push(e);return e},querySelectorAll(){return []}};
let mock={messages:[],tasks:[],shared:[],connected:true,open:true,preview:false,phase:"idle",auto:true,bridge_status:{},bindings:{"DSH":{"title":"DSH test session"}},credential_target:"saved"};
const calls=[];
let selection=null;const ctx={document:doc,window:{getSelection:()=>selection},navigator:{},console,confirm:()=>true,prompt(){},setTimeout(){return 1},clearTimeout(){},fetch:async(path,o)=>{calls.push([path,o]);return {ok:true,json:async()=>structuredClone(mock)}}};
vm.createContext(ctx);vm.runInContext(html.split("<script>")[1].split("</script>")[0],ctx);
const tick=()=>new Promise(r=>setImmediate(r));
async function refresh(){await vm.runInContext("refresh()",ctx)}
(async()=>{
 await tick();assert.equal(ids.get("send").disabled,false);assert.equal(ids.get("continue").disabled,true);
 assert.equal(ids.get("target").value,"saved");assert.equal(doc.getElementById("DSH-title").value,"DSH test session");
 mock={...mock,session:{version:3,session_id:"test"},phase:"talking",expected:"DSH",armed:true,round:{index:1,replies:0},bridge_status:{"DSH":"第 1 轮：指令已提交窗口，等待实际回复"}};
 ids.get("message").value="你好";ids.get("send").click();await tick();
 assert.equal(JSON.parse(calls.find(x=>x[0]==="/api/send")[1].body).body,"你好");assert.equal(ids.get("message").value,"");
 assert.equal(ids.get("send").disabled,true);assert.equal(ids.get("continue").disabled,true);assert.equal(ids.get("replyCount").textContent,"0 / 2");
 ids.get("message").value="提前写好的补充";ids.get("message").oninput();
 mock={...mock,expected:"GPT",round:{index:1,replies:1}};await refresh();
 assert.equal(ids.get("send").disabled,true);assert.equal(ids.get("replyCount").textContent,"1 / 2");
 mock={...mock,expected:null,phase:"waiting_host",round:{index:1,replies:2}};await refresh();
 assert.equal(ids.get("send").disabled,false);assert.equal(ids.get("continue").disabled,true);assert.equal(ids.get("message").value,"提前写好的补充");assert.equal(ids.get("replyCount").textContent,"2 / 2");
 ids.get("message").value="";ids.get("message").oninput();assert.equal(ids.get("continue").disabled,false);
 mock={...mock,phase:"talking",expected:"DSH",round:{index:2,replies:0}};ids.get("continue").click();await tick();
 assert.equal(JSON.parse(calls.filter(x=>x[0]==="/api/send").at(-1)[1].body).body,"继续");
 assert(ids.get("continue").disabled);assert(ids.get("send").disabled);
 // Preserve selected words while new messages arrive.
 const log=ids.get("log");selection={isCollapsed:false,anchorNode:log,focusNode:log};
 const priorChildren=log.children;
 mock={...mock,messages:[{path:"new",speaker:"用户",body:"可复制",session_id:"test",timestamp:"2026-01-01T13:00:00+08:00"}]};
 await refresh();assert.strictEqual(log.children,priorChildren);
 selection=null;await refresh();assert.notStrictEqual(log.children,priorChildren);
 // Expose per-slot fallback without unpairing.
 mock={...mock,auto:true,manual_switch_available:true,slot_id:["test",3,"GPT"],expected:"GPT"};
 await refresh();assert.equal(ids.get("manualSlot").hidden,false);
 ids.get("manualSlot").click();await tick();assert.deepEqual(JSON.parse(calls.find(x=>x[0]==="/api/manual-slot")[1].body).slot_id,["test",3,"GPT"]);
 mock={...mock,expected:"GPT",reply_available:true,slot_id:["test",3,"GPT"]};
 await refresh();assert.equal(ids.get("pasteReply").hidden,false);
 ids.get("pasteReply").click();ids.get("replyText").value="XC_REPLY test\nreply\nXC_END test";
 ids.get("submitReply").click();await tick();
 assert.deepEqual(JSON.parse(calls.find(x=>x[0]==="/api/local-reply")[1].body),{slot_id:["test",3,"GPT"],text:"XC_REPLY test\nreply\nXC_END test",confirmed:true});
 mock={...mock,phase:"stopped",expected:null,open:false,reply_available:false};ids.get("stop").click();await tick();assert(calls.some(x=>x[0]==="/api/stop"));assert(ids.get("send").disabled);
 console.log("UI simulation: pair 0/2→1/2→2/2, draft preserved, owner continues, STOP passed");
})().catch(e=>{console.error(e);process.exitCode=1});
