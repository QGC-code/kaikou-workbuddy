"use strict";
(() => {
  const panel = document.getElementById("activity");
  const labels = {flashcard:"回忆卡", syntax_explorer:"句法精读", error_repair:"纠错练习",
    sentence_builder:"组句", semantic_contrast:"用法辨析", active_recall:"主动回忆",
    passage_reader:"阅读全文", transfer_challenge:"迁移练习", dashboard:"学习记录"};
  const memory = new Map();
  const drafts = {
    getItem(key) {try {return localStorage.getItem(key) ?? memory.get(key);} catch {return memory.get(key);}},
    setItem(key,value) {memory.set(key,value);try {localStorage.setItem(key,value);} catch {}},
    removeItem(key) {memory.delete(key);try {localStorage.removeItem(key);} catch {}}
  };
  const draftKey = (task, index) => "kaikou.activity." + JSON.stringify([task,index]);
  function element(parent, tag, text) {
    const child = document.createElement(tag);
    if (text !== undefined) child.textContent = text;
    parent.append(child);
    return child;
  }
  async function send(payload) {
    if (window.kaikouHost) return window.kaikouHost("submit_activity",payload);
    const response = await fetch("/api/attempt",{method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(payload)});
    const receipt = await response.json();
    if (!response.ok) {const error=Error(receipt.error); error.status=response.status; throw error;}
    return receipt;
  }
  function renderNode(view, item, index) {
    const article = element(panel,"article");
    element(article,"h3",labels[item.kind]);
    element(article,"p",item.prompt);
    const key = draftKey(view.task,index);
    const draft = JSON.parse(drafts.getItem(key) || "{}");
    if (item.detail) {
      const reveal = element(article,"button",item.kind==="flashcard" ? "翻面核对" : "展开讲解");
      const detail = element(article,"p","");
      const status = element(article,"p","");
      status.setAttribute("role","status");
      reveal.onclick = async () => {
        reveal.disabled = true;
        const data = {requestId:crypto.randomUUID(),task:view.task,index,revision:view.revision,raw:item.detail,hintStatus:"prepared"};
        try {
          const prepared = await send(data);
          view.revision = prepared.revision;
          detail.textContent = item.detail;
          const confirmed = await send({...data,requestId:crypto.randomUUID(),revision:view.revision,
            hintStatus:"revealed",preparedId:prepared.id});
          view.revision = confirmed.revision;
        } catch(error) {status.textContent=error.message; reveal.disabled=false;}
      };
    }
    if (["syntax_explorer","dashboard","passage_reader"].includes(item.kind)) return;
    const label = element(article,"label","我的回答 ");
    const input = element(label,item.options && item.kind!=="sentence_builder" ? "select" : "textarea");
    if (input.tagName==="SELECT") {
      element(input,"option","").value="";
      for (const option of item.options) element(input,"option",option);
    }
    input.value = draft.raw || "";
    const remember = () => drafts.setItem(key,JSON.stringify({raw:input.value}));
    input.addEventListener("input",remember);
    if (item.kind==="sentence_builder") {
      for (const word of item.options) {
        const button = element(article,"button",word);
        button.onclick = () => {if (input.disabled) return; input.value = [input.value,word].filter(Boolean).join(" ");remember();};
      }
    }
    const save = element(article,"button","提交本次回答");
    const status = element(article,"p");
    status.setAttribute("role","status");
    let pending = draft.pending;
    if (pending) {input.disabled = true; save.textContent="核对上次提交";}
    save.onclick = async () => {
      if (!input.value.trim()) {input.focus();return;}
      save.disabled = true;
      try {
        pending ??= {requestId:crypto.randomUUID(),task:view.task,index,revision:view.revision,raw:input.value};
        drafts.setItem(key,JSON.stringify({raw:pending.raw,pending}));
        input.disabled = true;
        const receipt = await send(pending);
        drafts.removeItem(key);
        status.textContent = "已保存 · " + receipt.id + (receipt.result ? " · "+receipt.result : "");
        view.revision = receipt.revision;
        if (!view.formal) {
          pending = null;input.disabled = false;save.disabled = false;save.textContent = "提交新的尝试";
        }
      } catch(error) {
        status.textContent = error.message;
        save.disabled = false;
        const restore = element(status,"button","保留草稿，重读当前题");
        restore.onclick = () => {if (error.status===409) remember(); load();};
      }
    };
  }
  async function readActivity() {
    if (window.kaikouHost) return window.kaikouHost("read_activity");
    const response = await fetch("/api/activity");
    if (!response.ok) throw Error("当前练习暂未载入。");
    return response.json();
  }
  let generation = 0;
  async function load() {
    const request = ++generation;
    try {
      const view = await readActivity();
      if (request!==generation) return;
      panel.replaceChildren();
      panel.hidden = true;
      if (!view.nodes.length && !view.fallback && view.stage!=="AWAITING_FEEDBACK") return;
      panel.hidden = false;
      element(panel,"h2",view.stage==="AWAITING_FEEDBACK" ? "原答已保存，等待聊天反馈" : "本课练习");
      if (view.fallback) element(panel,"p",view.fallback);
      view.nodes.forEach((item,index)=>renderNode(view,item,index));
    } catch(error) {panel.hidden=false;element(panel,"p",error.message);}
  }
  document.getElementById("refresh")?.addEventListener("click",load);
  load();
})();
