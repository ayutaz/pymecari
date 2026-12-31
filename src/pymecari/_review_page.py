# ruff: noqa: E501
"""Self-contained review page. No server, remote resources or embedded records."""

PAGE = r"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>読みの校正 · pymecari</title>
<style>
body{font:16px/1.7 system-ui;background:#f3f6f7;color:#163438;margin:3vh auto;width:min(92%,54rem)}
header{position:sticky;top:0;background:#f3f6f7;padding:1rem 0}
h1{font-size:1.4rem} section{background:white;border-radius:.7rem;margin:.8rem 0;padding:1rem}
mark{background:#ffe5a6;padding:.15em}input,button{font:inherit;max-width:95%}
button{background:#11645b;color:white;padding:.45rem 1rem;border:0;border-radius:.4rem}
label{display:block;margin:.5rem 0}p{white-space:pre-wrap;overflow-wrap:anywhere}
small{color:#41636a}</style>
<header><h1>読みの校正</h1>
<input type=file accept=".jsonl" aria-label="候補ファイル"><button disabled>承認分を保存</button>
<div role=status>scan の JSONL を選んでください。処理はこの端末内で完結します。</div></header>
<main></main>
<script>
"use strict";
const pick=document.querySelector("input"),save=document.querySelector("button"),
area=document.querySelector("main"),info=document.querySelector("[role=status]");
let edits=[];
function node(parent,tag,content=""){
 const el=document.createElement(tag); el.textContent=content;parent.append(el);return el;
}
function field(box,label,value){
 const input=node(node(box,"label",label+" "),"input");input.value=value;return input;
}
function update(){
 const count=edits.filter(e=>e.ok.checked).length;
 save.disabled=!count; info.textContent=edits.length+" 件中 "+count+" 件を承認";
}
pick.onchange=async()=>{
 area.replaceChildren();edits=[];save.disabled=true;pick.disabled=true;
 try{
  for(const line of (await pick.files[0].text()).split(/\r?\n/)){
   if(!line.trim())continue;
   const row=JSON.parse(line),{id,text,start,end,surface}=row,chars=Array.from(text);
   if(typeof text!=="string"||typeof id!=="string"||!id.trim()||!Number.isInteger(start)||
      !Number.isInteger(end)||start<0||end<=start||end>chars.length||
      chars.slice(start,end).join("")!==surface)throw Error();
   const box=node(area,"section"),p=node(box,"p",chars.slice(0,start).join(""));
   node(p,"mark",surface);p.append(chars.slice(end).join(""));
   node(box,"small",[id,row.reason,"推定 "+(row.current??"範囲不明"),"比較 "+(row.other??"—")].join("　"));
   const pron=field(box,"読み（ひらがな）",row.pron||row.other||row.current||""),
    left=field(box,"直前",chars.slice(Math.max(0,start-3),start).join("")),
    right=field(box,"直後",chars.slice(end,end+3).join("")),
    reason=field(box,"理由",row.reason||""),ok=field(box,"承認","");
   ok.type="checkbox";ok.onchange=update;
   for(const f of [pron,left,right,reason])f.oninput=()=>{ok.checked=false;update()};
   edits.push({row,pron,left,right,reason,ok});
  }
  update();
 }catch{area.replaceChildren();edits=[];info.textContent="候補の形式または文字位置が不正です。"}
 finally{pick.disabled=false}
};
save.onclick=()=>{
 const lines=[];
 for(const {row,pron,left,right,reason,ok} of edits){
  if(!ok.checked)continue;
  const {id,text,start,end,surface}=row,chars=Array.from(text);
  if(!/^[ぁ-ゖー]+$/u.test(pron.value)||!reason.value.trim()||
     !(left.value||right.value)||!chars.slice(0,start).join("").endsWith(left.value)||
     !chars.slice(end).join("").startsWith(right.value)){
   info.textContent=id+" の読み・理由・文脈を確認してください。前後いずれかの文脈が必要です。";return;
  }
  lines.push(JSON.stringify({id,text,start,end,surface,pron:pron.value,left:left.value,
   right:right.value,reason:reason.value,approved:true}));
 }
 if(!lines.length)return;
 const link=document.createElement("a");
 link.href=URL.createObjectURL(new Blob([lines.join("\n")+"\n"],{type:"application/x-ndjson"}));
 link.download="approved.jsonl";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),10000);
};
</script></html>
"""
