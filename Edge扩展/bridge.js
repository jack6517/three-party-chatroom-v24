// Executed in the bound original chat tab only. No reads of chat messages or account credentials.
async function edgeAction(mode, expectedUrl, instruction='', deadline=0) {
  const same=()=>location.origin+location.pathname===expectedUrl && location.origin==='https://chatgpt.com';
  if(!same())return 'failed:TAB_CHANGED';
  const visible=e=>!!(e&&e.isConnected&&e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden'&&getComputedStyle(e).display!=='none');
  const enabled=e=>visible(e)&&!e.disabled&&e.getAttribute('aria-disabled')!=='true';
  const all=s=>[...document.querySelectorAll(s)];
  const label=e=>[e.getAttribute('aria-label'),e.getAttribute('title'),e.getAttribute('data-testid')].filter(Boolean);
  const buttons=()=>all('button,[role="button"]').filter(visible);
  const stops=()=>buttons().filter(e=>e.getAttribute('data-testid')==='stop-button'||label(e).some(s=>/stop (generating|streaming|response|answer)|停止(生成|回答|回复)|停止响应/i.test(s)));
  const send=()=>buttons().filter(e=>enabled(e)&&!stops().includes(e)&&(e.getAttribute('data-testid')==='send-button'||label(e).some(s=>/^(send( prompt| message| request)?|发送(消息|提示|提示词)?)$/i.test(s))));
  const idle=()=>{
    const matches=buttons().filter(e=>enabled(e)&&label(e).some(s=>/^(听写|dictate|dictation|voice input)$/i.test(s)));
    // Prefer controls in the unique verified editor's own form, only when it
    // actually contains a candidate. Keep all other checks fail-closed.
    const form=editor.closest?.('form');
    const local=form?matches.filter(e=>form.contains(e)):[];
    return local.length?local:matches;
  };
  // Exact user-tested label, role, and editable type; require a single match.
  const editors=()=>all('div[role="textbox"][contenteditable="true"][aria-label="询问 ChatGPT"],div[role="textbox"][contenteditable="true"][aria-label="Ask ChatGPT"]').filter(enabled);
  // Rich-text editors may render a single newline as an empty paragraph. Compare
  // text tokens, not formatting whitespace (paragraphs, soft line endings).
  const normalize=s=>s.replace(/\r\n?/g,'\n').replace(/\u00a0/g,' ').replace(/[\u200b\ufeff]/g,'').replace(/\s+/g,' ').trim();
  const value=e=>normalize(e.innerText??e.textContent??'');
  const pause=ms=>new Promise(r=>setTimeout(r,ms));
  const es=editors();
  if(es.length!==1)return 'failed:'+(es.length?'EDITOR_AMBIGUOUS':'EDITOR_MISSING');
  const editor=es[0];
  const readiness=()=>{
    if(stops().length)return 'GENERATING';
    if(value(editor)!=='')return 'DRAFT';
    const count=idle().length;
    return count===1?'':count===0?'IDLE_MISSING':'IDLE_AMBIGUOUS';
  };
  if(mode==='probe'){const reason=readiness();return reason?'busy:'+reason:'ready';}
  if(mode==='prepare'){
    if(!instruction)return 'failed';
    const reason=readiness();if(reason)return 'busy:'+reason;
    if(!same()||editors().length!==1||editors()[0]!==editor)return 'failed';
    editor.focus();
    if(document.activeElement!==editor&&!editor.matches(':focus-within'))return 'failed:FOCUS';
    // No Enter or auto-click until local host issues a separate permit.
    try{document.execCommand('insertText',false,instruction);}catch{return 'uncertain:写入异常';}
    // Rendering of the editor and button is asynchronous. Do not mistake an
    // intermediate frame for a definitive failure. Never click in prepare.
    for(let i=0;i<12;i++){
      await pause(180);
      if(!same()||editors().length!==1||editors()[0]!==editor)return 'uncertain:会话或输入框变化';
      if(stops().length)return 'uncertain:检测到正在生成';
      if(value(editor)===normalize(instruction)&&send().length===1)return 'prepared';
    }
    if(value(editor)!==normalize(instruction))return 'uncertain:草稿内容校验不一致';
    return 'uncertain:发送按钮未唯一就绪（'+send().length+'）';
  }
  if(mode==='cleanup'){
    if(!instruction||value(editor)!==normalize(instruction))return 'uncertain';
    try{
      editor.focus();const range=document.createRange();range.selectNodeContents(editor);
      const sel=window.getSelection();sel.removeAllRanges();sel.addRange(range);
      document.execCommand('delete',false,null);await pause(120);
      return same()&&editors().length===1&&editors()[0]===editor&&value(editor)===''?'canceled':'uncertain';
    }catch{return 'uncertain';}
  }
  if(mode==='send'){
    const s=send();
    if(!deadline||Date.now()>deadline)return 'uncertain:发送授权过期';
    if(!instruction||!same()||stops().length||value(editor)!==normalize(instruction)||s.length!==1)return 'uncertain:发送前校验未通过';
    // Only called after a one-time permit; no fallback keyboard simulation.
    // Click once, then observe the composer. A click alone is not confirmation.
    try{s[0].click();}catch{return 'uncertain:发送按钮点击异常';}
    for(let i=0;i<15;i++){
      await pause(180);
      if(!same())return 'uncertain:发送后会话变化';
      const es=editors();
      if(es.length===1 && value(es[0])==='' && (stops().length>0||send().length===0))return 'sent';
      if(es.length!==1 && stops().length>0)return 'sent';
    }
    return 'uncertain:点击后未确认提交（不会再次点击）';
  }
  return 'failed';
}
if(typeof module!=='undefined')module.exports={edgeAction};

// Only read the latest, explicitly dispatched user message and its single
// adjacent assistant response. No scanning textual contents of old messages.
function edgeReadReply(expectedUrl,instruction,ticket) {
  if(location.origin+location.pathname!==expectedUrl||location.origin!=='https://chatgpt.com')return {state:'changed'};
  if(!/^[a-f0-9]{32}$/.test(ticket))return {state:'changed'};
  const visible=e=>e&&e.isConnected&&e.getClientRects().length>0&&getComputedStyle(e).visibility!=='hidden'&&getComputedStyle(e).display!=='none';
  const rows=[...document.querySelectorAll('[data-message-author-role="user"],[data-message-author-role="assistant"]')].filter(visible);
  // Require the last two rendered message containers in order, with no nested duplicate.
  const last=rows.at(-1),user=rows.at(-2);
  if(!last||last.getAttribute('data-message-author-role')!=='assistant'||!user||user.getAttribute('data-message-author-role')!=='user')return {state:'waiting'};
  if(user.contains(last)||last.contains(user))return {state:'changed'};
  const normalize=s=>s.replace(/\r\n?/g,'\n').replace(/\u00a0/g,' ').replace(/[\u200b\ufeff]/g,'').replace(/\s+/g,' ').trim();
  if(normalize(user.innerText||'')!==normalize(instruction))return {state:'waiting'};
  // Require generation to have finished (including common localized stop labels)
  const stops=[...document.querySelectorAll('button,[role="button"]')].filter(visible).some(e=>e.getAttribute('data-testid')==='stop-button'||[e.getAttribute('aria-label'),e.getAttribute('title')].some(s=>s&&/stop (generating|streaming|response|answer)|停止(生成|回答|回复)|停止响应/i.test(s)));
  if(stops)return {state:'waiting'};
  // Read one unique rendered markdown content container, not action labels or tool panels.
  const blocks=[...last.querySelectorAll('.markdown')].filter(visible);
  const outer=blocks.filter(e=>!blocks.some(other=>other!==e&&other.contains(e)));
  if(outer.length!==1)return {state:'waiting'};
  const text=(outer[0].innerText||'').replace(/\r\n?/g,'\n').trim();
  if(!text.startsWith('XC_REPLY '+ticket+'\n')||!text.endsWith('\nXC_END '+ticket)||text.length>49000)return {state:'waiting'};
  return {state:'ready',text};
}
if(typeof module!=='undefined')module.exports.edgeReadReply=edgeReadReply;
