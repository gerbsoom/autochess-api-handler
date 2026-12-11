"use strict";
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n};
const short=n=>String(n||"").replace(/\s*\([^)]*\)\s*$/, "");
const value=v=>v===null||v===undefined?"—":String(v);
const resultNames={win:"Sieg",loss:"Niederlage",gap:"Lücke"};
let mode=null, revision=null, selectedMatch=null, selectedRound=null, requestEpoch=0;
async function get(path){const r=await fetch(path,{cache:"no-store"});const data=await r.json();if(!r.ok)throw new Error(data.error||"HTTP "+r.status);return data}
function failure(e){$("error").hidden=false;$("error").textContent=e.message;$("connection").textContent="Verbindung gestört";$("connection").className="pill error";}
function success(){ $("error").hidden=true;}
function metric(label,v,cls=""){const n=el("div","metric");n.append(el("span","",label),el("strong",cls,value(v)));return n}
function titleFor(u){return [u.name, u.kind==="underlord"?"Underlord":("Tier "+value(u.tier)+" · "+value(u.rank)+" Sterne"), "ID "+u.id+" · "+u.x+","+u.y, u.alliances?.map(a=>short(a.name)).join(", "), u.items?.map(i=>i.name).join(", "),u.kills!=null?"Kills: "+u.kills:""].filter(Boolean).join("\n")}
function unit(u,shop=false){const n=el("div","unit t"+(u.tier||1)+" "+(u.kind||""));n.append(el("div","name",short(u.name)));const sub=shop?(value(u.cost)+" Gold "+(u.combine_three?"· ★★★":u.combine_two?"· ★★":"")):u.kind==="underlord"?"UL · Stufe "+value(u.rank):u.kind==="object"?"Objekt": "★".repeat(Math.max(0,Math.min(3,Number(u.rank)||0)))+" · T"+value(u.tier);
n.append(el("div","stars",sub));if(!shop&&u.items?.length)n.append(el("div","mini","◆ "+u.items.map(i=>short(i.name)).join(", ")));else if(!shop&&u.alliances?.length)n.append(el("div","mini",u.alliances.map(a=>short(a.name)).join(" · ")));n.title=shop?u.name+" · "+sub:titleFor(u);return n}
function blank(n,msg){n.replaceChildren(el("div","empty-msg",msg))}
function field(target,units,rows){const out=document.createDocumentFragment();for(const y of rows){for(let x=0;x<8;x++){const us=units.filter(u=>u.x===x&&u.y===y);const n=el("div","cell "+((x+y)%2===0?"alt ":"")+(us.length?"":"empty"));n.dataset.pos=x+","+y;for(const u of us)n.append(unit(u));out.append(n)}}target.replaceChildren(out)}
function render(state){const p=state.player;
 $("mode-label").textContent=state.mode==="live"?"LIVE · EIGENANSICHT":"REPLAY · AUFGEZEICHNET";
 $("player-title").textContent=p?.persona_name||"Warte auf GSI-Daten";
 let caption=state.note||"";
 if(state.round_result){const r=state.round_result;caption="Kampf "+state.selected_round+" · "+(resultNames[r.result]||r.result)+" · "+value(r.duration)+" s · "+value(r.health_after)+" Leben danach"}
 $("subtitle").textContent=caption;
 const r=state.selected_round??p?.round_hint;
 const score=(p?.wins!=null&&p?.losses!=null)?p.wins+" : "+p.losses:"—";
 $("metrics").replaceChildren(metric(state.mode==="replay"?"Kampfrunde":"Runde ≈",r),metric("Level",p?.level),metric("Gold",p?.gold,"gold"),metric("Leben vor Ergebnis",p?.health,"green"),metric("Siege : Niederlagen",score),metric("Nettovermögen",p?.net_worth));
 const board=p?.board||[],bench=p?.bench||[];
 field($("board"),board,[3,2,1,0]);field($("bench"),bench,[-1]);
 $("board-count").textContent=board.filter(u=>u.kind==="hero").length+" / "+value(p?.board_unit_limit)+" Helden";
 const alliances=(p?.alliances||[]).filter(a=>a.count>0||a.bench>0).sort((a,b)=>b.count-a.count||a.name.localeCompare(b.name));
 $("alliances").replaceChildren(...alliances.map(a=>{const n=el("div","alliance");const label=el("span","",short(a.name));if(a.bench)label.append(el("small",""," +"+a.bench+" Bank"));n.append(label,el("b","",a.count));return n}));if(!alliances.length)blank($("alliances"),"Keine Allianzen erfasst");
 const allunits=[...board,...bench];const items=p?.items||[];
 $("items").replaceChildren(...items.map(i=>{const n=el("div","item");const owner=allunits.find(u=>u.entindex===i.assigned_entindex);n.append(el("span","",i.name),el("small","",owner?short(owner.name):i.assigned_entindex!=null?"Entität #"+i.assigned_entindex:"Nicht zugewiesen"));return n}));if(!items.length)blank($("items"),"Keine Items erfasst");
 $("shop-label").textContent=p?.shop_available?"Seq-abgeglichen":"Keine passende Private-Seq";
 $("shop").replaceChildren(...(p?.shop||[]).map(u=>unit(u,true)));if(!p?.shop?.length)blank($("shop"),"Kein Shop-Angebot im ausgewählten Snapshot.");
 $("sequence").textContent="SEQ "+value(p?.sequence_number)+" · REV "+value(state.revision);
 $("status-note").textContent=state.observed_at?"Zeitstempel UTC: "+state.observed_at: "Kein Empfangszeitstempel im Snapshot verfügbar.";
}
function connection(text,style){$("connection").textContent=text;$("connection").className="pill "+style}
async function replayRender(){const token=++requestEpoch;try{const q=new URLSearchParams({match:selectedMatch});if(selectedRound)q.set("round",selectedRound);const s=await get("/api/v1/state?"+q);if(token!==requestEpoch)return;render(s);success();connection("Replay · offline","replay")}catch(e){if(token===requestEpoch)failure(e)}}
async function matchChanged(){selectedMatch=$("match").value;const token=++requestEpoch;try{const rounds=await get("/api/v1/rounds?"+new URLSearchParams({match:selectedMatch}));if(token!==requestEpoch)return;$("round").replaceChildren(...rounds.map(r=>{const op=el("option","",r.round+" – "+(resultNames[r.result]||r.result));op.value=r.round;return op}));if(rounds.length){$("round").value=rounds[rounds.length-1].round;selectedRound=$("round").value}else selectedRound=null;await replayRender()}catch(e){if(token===requestEpoch)failure(e)}}
async function setupReplay(){ $("replay-controls").hidden=false;const matches=await get("/api/v1/matches");if(!matches.length){render({mode:"replay",revision:0,player:null,note:"Keine Partien in dieser Datenbank für den Account"});connection("Keine Partien","replay");return}
 $("match").replaceChildren(...matches.map((m,i)=>{const o=el("option","",(m.player||"Match")+" · "+value(m.wins)+":"+value(m.losses)+(m.place?" · Platz "+m.place:"")+" (#"+(i+1)+")");o.value=m.id;return o}));$("match").addEventListener("change",matchChanged);$("round").addEventListener("change",()=>{selectedRound=$("round").value;replayRender()});await matchChanged()}
async function poll(){try{const [state,h]=await Promise.all([get("/api/v1/state"),get("/api/v1/health")]);if(state.revision!==revision){revision=state.revision;render(state)}success();const age=h.last_heartbeat?Math.max(0,(Date.now()-Date.parse(h.last_heartbeat))/1000):null;connection(age===null?"Warte auf GSI":age>15?"Heartbeat "+Math.round(age)+" s alt":"Live · "+h.packets+" Pakete",age===null||age>15?"replay":"live");
 $("status-note").textContent=(h.last_heartbeat?"Letzter Heartbeat: "+h.last_heartbeat:"Noch kein Paket")+" · "+h.invalid+" ungültig · "+h.errors+" Fehler"+(h.last_error?" · "+h.last_error:"")+(h.stats_enabled?" · SQLite aktiv":" · SQLite optional");
}catch(e){failure(e)}finally{setTimeout(poll,1000)}}
(async()=>{try{const h=await get("/api/v1/health");mode=h.mode;if(mode==="replay")await setupReplay();else await poll()}catch(e){failure(e)}})();
