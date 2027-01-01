# ruff: noqa: E501
"""Self-contained review page. No server, remote resources or embedded records."""

PAGE = r"""<!doctype html><html lang="ja"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>読みの校正 · pymecari</title>
<style>
body{font:16px/1.7 system-ui;background:#f3f6f7;color:#163438;margin:3vh auto;width:min(92%,54rem)}
header{background:#f3f6f7;padding:1rem 0}
h1{font-size:1.4rem} section{background:white;border-radius:.7rem;margin:.8rem 0;padding:1rem}
mark{background:#ffe5a6;padding:.15em}input,button,select{font:inherit;max-width:95%}
button{margin:.18rem;cursor:pointer}button:disabled{opacity:.55;cursor:auto}button{background:#11645b;color:white;padding:.45rem 1rem;border:0;border-radius:.4rem}
label{display:block;margin:.5rem 0}p{white-space:pre-wrap;overflow-wrap:anywhere}
small{color:#41636a}</style>
<header><h1>読みの校正</h1>
<input id=pick type=file accept=".jsonl" aria-label="候補または作業履歴">
<button id=save disabled>承認分を保存</button> <button id=resume disabled>作業履歴を保存</button>
<div><input type=search id=query placeholder="単語・原文・理由を検索" aria-label="検索">
<select id=filter aria-label="絞り込み"><option value="">全件</option><option value="pending">未確認</option><option value="approved">承認</option><option value="rejected">却下</option><option value="diff">モデル差</option></select>
<select id=order aria-label="並び順"><option value="">入力順</option><option value="frequency">頻度順</option><option value="models">モデル差優先</option><option value="ambiguous">難読語優先</option></select></div>
<button id=prev>前</button> <button id=next>次</button> <button id=yes>表示分を承認</button> <button id=no>表示分を却下</button> <button id=undo>元に戻す</button>
<div role=status>scan の JSONL または保存した作業履歴を開いてください。外部通信はありません。</div></header>
<main></main>
<script>
"use strict";
const $=id=>document.getElementById(id),area=document.querySelector("main"),info=document.querySelector("[role=status]"),size=20;
let dirty=false;
window.addEventListener("beforeunload",event=>{
 if(dirty){event.preventDefault();event.returnValue=true}
});
let rows=[],visible=[],page=0,history=[],freq=new Map();
function node(parent,tag,content=""){
 const el=document.createElement(tag); el.textContent=content;parent.append(el);return el;
}
function field(box,label,value){
 const input=node(node(box,"label",label+" "),"input");input.value=value;return input;
}
function download(name,records){
 const link=document.createElement("a");
 link.href=URL.createObjectURL(new Blob(records.map(r=>JSON.stringify(r)+"\n"),{type:"application/x-ndjson"}));
 link.download=name+".jsonl";link.click();setTimeout(()=>URL.revokeObjectURL(link.href),10000);
}
function moras(r){
 const out=[],small="ぁぃぅぇぉゃゅょゎ";
 for(let i=0;i<r.pron.length;i++){
  const c=r.pron[i];
  out.push(!(small+"ーっん").includes(c)&&i+1<r.pron.length&&small.includes(r.pron[i+1])?c+r.pron[++i]:c);
 }
 return out;
}
function valid(r){
 const chars=Array.from(r.text);
 return /^[ぁ-ゖー]+$/u.test(r.pron)&&r.reason.trim()&&(r.left||r.right)&&
 chars.slice(0,r.start).join("").endsWith(r.left)&&chars.slice(r.end).join("").startsWith(r.right)&&
 (r.accent_type===null||(Number.isInteger(r.accent_type)&&r.accent_type>=0&&r.accent_type<=moras(r).length));
}
function snapshot(items){
 history.push(items.map(r=>[r.index,{...r}]));if(history.length>100)history.shift();
}
function status(){
 const count=rows.filter(r=>r.state==="approved").length;
 $("save").disabled=!count;$("resume").disabled=!rows.length;$("undo").disabled=!history.length;
 info.textContent=(dirty?"未保存 ・ ":"")+rows.length+"件中 "+count+"件承認 ・ 表示対象 "+visible.length+"件 ・ "+(page+1)+" / "+Math.max(1,Math.ceil(visible.length/size))+"ページ";
}
function decide(items,state){
 const bad=state==="approved"&&items.find(r=>!valid(r));
 if(bad){info.textContent=bad.id+" のひらがな・理由・前後の文脈・アクセント核を確認してください。";return}
 if(!items.length)return;dirty=true;snapshot(items);for(const r of items)r.state=state;render();
}
function card(r){
 const chars=Array.from(r.text),box=node(area,"section"),p=node(box,"p",chars.slice(0,r.start).join(""));
 node(p,"mark",r.surface);p.append(chars.slice(r.end).join(""));
 node(box,"small",[r.id,r.reason,"推定 "+(r.current??"範囲不明"),"比較 "+(r.other??"—"),freq.get(r.surface)+"件"].join("　"));
 const badge=node(box,"strong"),pitch=node(box,"div");
 function preview(){
  badge.textContent={pending:"未確認",approved:"承認",rejected:"却下"}[r.state];
  const a=r.accent_type;
  pitch.textContent=r.surface+" → "+r.pron+"　"+(a===null?"核未指定":moras(r).map((m,i)=>m+((a===1?i===0:i>0&&(a===0||i<a))?"高":"低")).join(" "));
 }
 for(const [k,label] of Object.entries({pron:"読み（ひらがな）",accent_type:"アクセント核（0 は平板、空欄は未指定）",left:"直前",right:"直後",reason:"理由"})){
  const f=field(box,label,r[k]??"");
  f.onfocus=()=>snapshot([r]);
  f.oninput=()=>{dirty=true;r[k]=k==="accent_type"?(f.value===""?null:(/^\d+$/.test(f.value)?Number(f.value):f.value)):f.value;r.state="pending";preview();status()};
 }
 preview();
 for(const [key,name] of Object.entries({approved:"承認",rejected:"却下",pending:"保留"}))node(box,"button",name).onclick=()=>decide([r],key);
}
function render(){
 const q=$("query").value,f=$("filter").value,o=$("order").value;
 const diff=r=>r.other!=null&&r.other!==r.current;
 visible=rows.filter(r=>(r.text.includes(q)||r.reason.includes(q))&&(!f||(f==="diff"?diff(r):r.state===f)));
 const rank=r=>o==="frequency"?freq.get(r.surface):o==="models"?Number(diff(r)):Number(r.reason==="ambiguous");
 if(o)visible.sort((a,b)=>rank(b)-rank(a));
 page=Math.max(0,Math.min(page,Math.ceil(visible.length/size)-1));
 $("prev").disabled=!page;$("next").disabled=(page+1)*size>=visible.length;
 $("yes").disabled=$("no").disabled=!visible.length;
 area.replaceChildren();visible.slice(page*size,(page+1)*size).forEach(card);status();
}
$("pick").onchange=async()=>{
 const file=$("pick").files[0];if(!file)return;
 $("pick").disabled=true;
 try{
  const data=[],counts=new Map();
  for(const line of (await file.text()).split(/\r?\n/)){
   if(!line.trim())continue;
   const row=JSON.parse(line),{id,text,start,end,surface}=row,chars=Array.from(text);
   if(typeof text!=="string"||typeof id!=="string"||!id.trim()||!Number.isInteger(start)||
      !Number.isInteger(end)||start<0||end<=start||end>chars.length||chars.slice(start,end).join("")!==surface)throw Error();
   const saved=row.session==="pymecari-review-1";
   const item={...row,index:data.length,pron:saved?row.pron:(row.pron||row.other||row.current||""),
    reason:row.reason??"",left:row.left??chars.slice(Math.max(0,start-3),start).join(""),
    right:row.right??chars.slice(end,end+3).join(""),accent_type:row.accent_type??null,state:saved?row.state:"pending"};
   if(![item.left,item.right,item.pron,item.reason].every(v=>typeof v==="string")||!["pending","approved","rejected"].includes(item.state))throw Error();
   data.push(item);counts.set(surface,(counts.get(surface)||0)+1);
  }
  if(dirty&&!window.confirm("未保存の変更を破棄して読み込みますか？"))return;
  dirty=false;rows=data;history=[];freq=counts;page=0;render();
 }catch{info.textContent="候補の形式または文字位置が不正です。"}
 finally{$("pick").disabled=false;$("pick").value=""}
};
for(const id of ["query","filter","order"])$(id).oninput=()=>{page=0;render()};
$("prev").onclick=()=>{page--;render()};$("next").onclick=()=>{page++;render()};
$("undo").onclick=()=>{dirty=true;for(const [i,old] of history.pop())rows[i]=old;render()};
$("yes").onclick=()=>decide(visible.slice(page*size,(page+1)*size),"approved");
$("no").onclick=()=>decide(visible.slice(page*size,(page+1)*size),"rejected");
$("resume").onclick=()=>{download("session",rows.map(r=>({...r,session:"pymecari-review-1",approved:false})));dirty=false;status()};
$("save").onclick=()=>{
 const approved=rows.filter(r=>r.state==="approved");
 if(!approved.every(valid)){info.textContent="承認した入力を確認してください";return}
 download("approved",approved.map(({id,text,start,end,surface,pron,left,right,reason,accent_type})=>({id,text,start,end,surface,pron,left,right,reason,accent_type,approved:true})));
};
render();
</script></html>
"""
