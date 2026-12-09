"use strict";
// The host is the embedding window. Pin the parent origin on its initialize response.
window.kaikouHost = (() => {
  const pending = new Map();
  let origin = null;
  function call(method, params) {
    const id = crypto.randomUUID();
    return new Promise((resolve,reject) => {
      const timer = setTimeout(()=>{pending.delete(id);reject(Error("宿主未确认，请保留原回答并重试。"));},15000);
      pending.set(id,{resolve,reject,timer,method});
      window.parent.postMessage({jsonrpc:"2.0",id,method,params}, origin && origin!=="null" ? origin : "*");
    });
  }
  window.addEventListener("message",event=>{
    if (event.source!==window.parent || (origin!==null && event.origin!==origin)) return;
    const data=event.data;
    if (data?.jsonrpc!=="2.0") return;
    const task=pending.get(data.id);
    if (!task) return;
    pending.delete(data.id);
    clearTimeout(task.timer);
    if (data.error) {task.reject(Error(data.error.message));return;}
    if (task.method==="ui/initialize") origin=event.origin;
    task.resolve(data.result);
  });
  const ready=call("ui/initialize",{appInfo:{name:"kaikou",version:"4.0.0-rc.1"},
    appCapabilities:{},protocolVersion:"2026-01-26"}).then(result=>{
    if(result.protocolVersion!=="2026-01-26") throw Error("请在独立工作台继续本课。");
    window.parent.postMessage({jsonrpc:"2.0",method:"ui/notifications/initialized",params:{}},
      origin && origin!=="null" ? origin : "*");
  });
  return async (name,args={})=>{
    await ready;
    const result=await call("tools/call",{name,arguments:args});
    if (result.isError) throw Error(result.content?.[0]?.text || "宿主未确认保存。");
    return result.structuredContent;
  };
})();
