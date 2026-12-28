document.getElementById('bind').onclick=async()=>{
 try{
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  const url=new URL(tab.url);
  if(url.origin!=='https://chatgpt.com'||!/(?:^|\/)c\/[^/]+\/?$/.test(url.pathname)){throw Error('请先打开GPT的原会话');}
  const original=url.origin+url.pathname;
  const params=new URLSearchParams({tab:String(tab.id),url:original});
  await chrome.tabs.create({url:chrome.runtime.getURL('connection.html')+'?'+params});
  window.close();
 }catch(e){document.getElementById('result').textContent=e.message||'绑定失败';}
};
