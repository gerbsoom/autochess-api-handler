"use strict";
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n};
const short=n=>String(n||"").replace(/\s*\([^)]*\)\s*$/, "");
const value=v=>v===null||v===undefined?"—":String(v);
const resultNames={win:"Sieg",loss:"Niederlage",gap:"Lücke"};
const LIVE_POLL_MS = 250;
let revision=null, selectedMatch=null, selectedRound=null, requestEpoch=0, lastLiveState=null;
if (new URLSearchParams(location.search).get("timing") === "1") {
 const clock = $("timing-clock");
 clock.hidden = false;
 function updateClock() {
  const timestamp = new Date().toISOString();
  clock.dateTime = timestamp;
  clock.textContent = timestamp;
  requestAnimationFrame(updateClock);
 }
 updateClock();
}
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
 renderCardStack(state);
 renderStarter(state);
 renderRewards(state);
 $("sequence").textContent="SEQ "+value(p?.sequence_number)+" · REV "+value(state.revision);
 $("status-note").textContent=state.observed_at?"Zeitstempel UTC: "+state.observed_at: "Kein Empfangszeitstempel im Snapshot verfügbar.";
}
let starterKey, starterState, starterMatch, starterOpened;
const numberDe = new Intl.NumberFormat("de-DE");
function renderStarter(state) {
 const starter = state.starter;
 const key = state.mode + JSON.stringify(starter);
 if (key === starterKey) return;
 starterKey = key;
 starterState = starter;
 const panel = $("starter-panel");
 const select = $("starter-wave");
 const previous = starterMatch === starter?.match_id ? select.value : "latest";
 if (starterMatch !== starter?.match_id) {
  starterMatch = starter?.match_id;
  panel.open = starterOpened = false;
 }
 if (!starterOpened && state.mode === "live" && (starter?.status === "offered" || starter?.status === "reroll_pending")) {
  panel.open = starterOpened = true;
 }
 panel.hidden = !starter || (!starter.waves.length && !starter.selection && starter.status !== "reroll_pending");
 if (panel.hidden) return;
 select.replaceChildren(el("option", "", "Letzter Stand"));
 select.firstChild.value = "latest";
 for (const wave of starter.waves) {
  const option = el("option", "", "Welle " + wave.number + " · SEQ " + wave.sequence + (wave.rerolled ? " · Reroll" : ""));
  option.value = wave.number;
  select.append(option);
 }
 select.value = Array.from(select.options).some(option => option.value === previous) ? previous : "latest";
 renderStarterWave();
}
function renderStarterWave() {
 const starter = starterState;
 const selected = $("starter-wave").value;
 const latest = starter.waves.at(-1);
 const wave = selected === "latest" ? (starter.awaiting_reroll_offer ? null : latest)
   : starter.waves.find(item => item.number === Number(selected));
 $("starter-summary").textContent = "Startauswahl · " + starter.waves.length + " beobachtete " + (starter.waves.length === 1 ? "Welle" : "Wellen");
 const options = $("starter-options");
 if (!wave) {
  options.replaceChildren();
  $("starter-note").textContent = starter.awaiting_reroll_offer ? "Die Angebote nach dem Reroll fehlen im Mitschnitt." : "Kein Startangebot erfasst.";
 } else {
  $("starter-note").textContent = "Die Anker sind beobachtet. Gestrichelte Plätze stehen für mögliche Ergänzungen aus Tier 1–3.";
  options.replaceChildren(...wave.options.map(option => {
   const card = el("article", "starter-option");
   const chosen = starter.selection?.wave === wave.number && starter.selection?.option === option.number;
   card.append(el("h4", "", "Option " + option.number + (chosen ? " · Auswahl abgeleitet" : "")),
    el("p", "starter-alliance", option.alliances.map(alliance => alliance.name).join(" · ")));
   const slots = el("ol", "starter-slots");
   for (const anchor of option.anchors) slots.append(el("li", "starter-anchor", anchor.name));
   const space = option.outcome_space;
   const model = space.alliance_model;
   const fixed = model?.guaranteed_heroes || [];
   for (const hero of fixed) slots.append(el("li", "starter-open", hero.name + " · Modell"));
   for (let i = fixed.length; i < 3; i++) slots.append(el("li", "starter-open", "Offen"));
   card.append(slots, el("p", "stack-note", space.status === "hypothetical" ?
    numberDe.format(space.with_repeats.count) + " vor Allianzfilter · " +
    numberDe.format(model.with_repeats) + " im Allianzmodell" : "Kandidatenraum unbekannt"));
   const history = option.historical_teams;
   if (history.sample) card.append(el("p", "stack-note", history.matches + " von " + history.sample + " früheren Teams mit diesem Ankerpaar · " + history.distinct + " verschiedene Kombinationen"));
   if (model || history.sample) {
    const detail = el("details", "starter-detail");
    detail.append(el("summary", "", "Modell und Stichprobe"));
    if (model) {
    detail.append(
     el("p", "stack-note", numberDe.format(model.without_repeats) + " im Allianzmodell ohne Wiederholungen · " + model.possible_extras + " mögliche Ergänzungen"));
    if (model.requirements.some(rule => !rule.verified_threshold)) {
     detail.append(el("p", "stack-note", "Für unbestätigte Allianzschwellen gilt im Modell ein Mitglied als Mindestbedingung."));
    }
    if (model.top_heroes.length) {
     detail.append(el("p", "stack-note", "Anteil an Modellkombinationen bei Gleichgewichtung"));
     for (const {hero, count} of model.top_heroes) {
      const share = el("div", "starter-share");
      const meter = el("progress");
      meter.value = count;
      meter.max = model.with_repeats;
      const percent = new Intl.NumberFormat("de-DE", {style:"percent", maximumFractionDigits:1}).format(count / model.with_repeats);
      meter.setAttribute("aria-label", hero.name + " " + percent);
      share.append(el("span", "", hero.name), meter, el("span", "", percent));
      detail.append(share);
     }
    }
    for (const example of model.example_teams) detail.append(el("p", "stack-note", "Modell · " + example.join(", ")));
    }
    for (const example of history.examples) detail.append(el("p", "stack-note", "Beobachtet ×" + example.count + " · " + example.team.join(", ")));
    card.append(detail);
   }
   return card;
  }));
 }
 const selection = starter.selection;
 const fit = selection?.model_fit;
 const fitText = fit ? (fit.outside_pool.length || fit.has_duplicates || fit.missing_alliances.length ?
  " · Abweichung vom Modell ohne Wiederholungen" : " · Im Modell ohne Wiederholungen") : "";
 $("starter-team").textContent = selection ?
  "Beobachtetes Startteam · SEQ " + selection.sequence + " · " + selection.team.map(hero => hero.name).join(", ") +
   (selection.status === "inferred" ? " · Welle " + selection.wave + ", Option " + selection.option + " abgeleitet"
    : selection.status === "ambiguous" ? " · Mehrere Ankerpaare passen" : " · Auswahl unbekannt") + fitText : "";
}
$("starter-wave").addEventListener("change", renderStarterWave);
let rewardsKey;
function renderRewards(state) {
 const rewards = state.item_rewards;
 const key = JSON.stringify(rewards);
 if (key === rewardsKey) return;
 rewardsKey = key;
 const current = $("reward-current");
 const history = $("reward-history");
 const waves = (rewards?.history || []).flat().filter(wave => wave.sequence !== rewards.current?.sequence);
 const typeLabels = {equipment_offensive:"Angriff", equipment_defensive:"Verteidigung", equipment_support:"Unterstützung", placeable:"Platzierbar"};
 if (rewards?.current) {
  const rows = rewards.current.choices.map(item => {
   const row = el("div", "item reward-choice");
   const details = [...new Set(item.variants.map(variant =>
    "T" + variant.tier + " · " + (typeLabels[variant.type] || variant.type)))].join(" / ");
   const label = el("span", "", item.name);
   if (details) label.append(el("small", "stack-detail", details));
   row.append(label, el("small", "", item.available === true ? "Verfügbar" :
    item.available === false ? "Nicht verfügbar" : "Status unbekannt"));
   return row;
  });
  current.replaceChildren(...rows);
 } else {
  blank(current, "Kein aktuelles Angebot bestätigt");
 }
 $("reward-history-panel").hidden = !waves.length;
 history.replaceChildren(...waves.reverse().map(wave =>
  el("p", "stack-note", "Angebot " + wave.reward_id + " · Welle " + wave.wave + (wave.reroll_flag ? " · Reroll-Flag" : "") +
   " · " + wave.choices.map(item => item.name).join(", "))));
}
const formatMs = n => n == null ? "—" : n < 1000 ? Math.round(n) + " ms" : (n / 1000).toFixed(1) + " s";
let stackEntries = [], stackKey, shopStale = false;
function renderStackEntries() {
 const query = $("stack-filter").value.trim().toLocaleLowerCase("de");
 const rows = stackEntries.filter(entry => entry.name.toLocaleLowerCase("de").includes(query));
 if (!rows.length) {
  const row = el("tr");
  const cell = el("td", "", query ? "Keine passenden Helden" : "Noch keine Einträge");
  cell.colSpan = 4;
  row.append(cell);
  $("stack-entries").replaceChildren(row);
  return;
 }
 $("stack-entries").replaceChildren(...rows.map(entry => {
  const row = el("tr");
  let availability = "Unbekannt";
  if (!shopStale && entry.own_shop_slots > 0) availability = "Im eigenen Shop ×" + entry.own_shop_slots;
  else if (entry.pool_status === "model_exhausted") availability = "0 im Replay-Modell";
  else if (entry.pool_status === "estimate") availability = entry.scenario_remaining + " im Replay-Modell";
  else if (entry.pool_status === "conflict") availability = "Modell widersprüchlich";
  else if (!shopStale && entry.own_shop_slots === 0) availability = "Gerade nicht angeboten";
  const sightings = el("td", "", entry.shop_appearances);
  if (entry.inferred_purchases > 0) {
   const label = entry.inferred_purchases === 1 ? " Kauf abgeleitet" : " Käufe abgeleitet";
   sightings.append(el("small", "stack-detail", entry.inferred_purchases + label));
  }
  if (entry.last_seen_generation != null) {
   const detail = entry.observed_generations_since_seen === 0 ? "Zuletzt in Gen. " + entry.last_seen_generation
    : "Seit " + entry.observed_generations_since_seen + " beob. Gen. nicht gesehen";
   sightings.append(el("small", "stack-detail", detail));
  }
  const own = el("td", "", value(entry.own_units));
  if (entry.own_ranks) {
   const ranks = Object.entries(entry.own_ranks).map(([rank, count]) => count + "× " + rank + "★");
   if (ranks.length) own.append(el("small", "stack-detail", ranks.join(" · ")));
  }
  const pool = el("td", "", availability);
  if (!shopStale && entry.pool_copies_upper_bound != null) {
   const detail = el("small", "stack-detail", "Modell-Obergrenze ≤ " + entry.pool_copies_upper_bound);
   detail.title = "Aus dem Verkaufswert folgen im Modell mindestens " + entry.paid_copies_lower_bound + " bezahlte Kopien im erfassten Bestand.";
   pool.append(detail);
  }
  if (entry.scenario_held != null) {
   const held = el("small", "stack-detail", entry.scenario_held + " gebunden · " +
    entry.scenario_held_own + " eigene · " + entry.scenario_held_other + " andere");
   held.title = "Replay-Modell aus sichtbaren Boards · andere Halter " + entry.scenario_other_holders;
   pool.append(held);
  }
  row.append(el("th", "", entry.name), sightings, own, pool);
  row.firstChild.scope = "row";
  return row;
 }));
}
$("stack-filter").addEventListener("input", renderStackEntries);
function renderCardStack(state, health, apiMs, disconnected = false) {
 const stack = state.card_stack;
 const shop = stack?.shop;
 const live = state.mode === "live";
 const ageMs = shop?.slots && shop.received_at && live ? Math.max(0, Date.now() - Date.parse(shop.received_at)) : null;
 const newStale = disconnected || (ageMs != null && ageMs > 15000);
 const status = !shop?.slots ? "Shop unbeobachtet" : newStale ? "Shop-Snapshot veraltet" : shop.locked ? "Gesperrt" : "Beobachtet";
 $("shop-label").textContent = status;
 const timing = [];
 if (shop?.slots) {
  timing.push("Generation " + value(shop.generation), "Shop-SEQ " + shop.sequence);
  if (shop.reroll_cost != null) timing.push("Reroll " + shop.reroll_cost + " Gold");
  if (stack.holdings_sequence != null && !stack.holdings_in_sync) timing.push("Board-SEQ " + stack.holdings_sequence);
 }
 if (live && health) {
  if (ageMs != null) timing.push("Shop-Alter " + formatMs(ageMs));
  if (health.last_packet_gap_ms != null) timing.push("GSI-Abstand " + formatMs(health.last_packet_gap_ms));
  if (health.last_ingest_ms != null) timing.push("GSI-Verarbeitung " + formatMs(health.last_ingest_ms));
  if (apiMs != null) timing.push("API " + formatMs(apiMs));
 }
 $("shop-timing").textContent = timing.join(" · ");
 const key = JSON.stringify(stack) + newStale;
 if (key === stackKey) return;
 stackKey = key;
 shopStale = newStale;
 stackEntries = [...(stack?.entries || [])].sort((a, b) =>
  b.shop_appearances - a.shop_appearances || a.name.localeCompare(b.name, "de"));
 const byId = new Map(stackEntries.map(entry => [entry.unit_id, entry]));
 const slots = shop?.slots || [null, null, null, null, null];
 $("shop").replaceChildren(...slots.map((card, index) => {
  if (!card) return el("div", "shop-slot-empty", (index + 1) + (shop?.slots ? " · Leer" : " · —"));
  const entry = byId.get(card.unit_id);
  const n = unit({name: entry.name, tier: entry.tier, cost: card.gold_cost}, true);
  const merge = card.merge ?? (card.combine_three ? {rank:3, source:"gsi"} :
   card.combine_two ? {rank:2, source:"gsi"} : null);
  if (merge && !newStale) {
   const source = merge.source === "gsi" ? "GSI" : "KO-Modell";
   const label = "Merge auf " + merge.rank + "★ · " + source;
   n.classList.add("shop-merge");
   n.append(el("div", "merge-badge", label));
   n.title += " · " + label;
  }
  if (entry.own_nominal_copies != null) {
   n.append(el("div", "mini", entry.own_nominal_copies + " eigene Basiskopien · Modell"));
  }
  if (entry.scenario_held != null) {
   n.append(el("div", "mini", "Replay · " + entry.scenario_held + " von " + entry.pool_capacity + " sichtbar gebunden"));
   const rest = entry.scenario_remaining != null ? "Rest im Modell " + entry.scenario_remaining
    : entry.pool_copies_upper_bound != null ? "Modell-Obergrenze ≤ " + entry.pool_copies_upper_bound
    : "Rest offen";
   n.append(el("div", "mini", rest));
  }
  n.append(el("div", "mini", entry.shop_appearances + "× im Shop gesehen"));
  n.setAttribute("aria-label", "Slot " + (index + 1) + ": " + n.title);
  return n;
 }));
 $("shop").classList.toggle("shop-stale", newStale);
 $("stack-summary").textContent = "Karten-Stack · " + (stack?.observed_generations ?? 0) + " beobachtete Shop-Generationen";
 const coverage = stack?.pool_coverage;
 let note = coverage ? "Replay-Modell nach sichtbaren Sternstufen · " + coverage.recent_active + " aktuell · " +
  coverage.eliminated + " ausgeschieden · " + coverage.missing_or_stale + " ohne frischen Stand" :
  "Der globale Restpool ist live unbekannt. Die Modell-Obergrenze verwendet nur den synchronen eigenen Bestand.";
 if (coverage?.oldest_active_age_seconds != null) note += " · Ältestes aktives Board " + coverage.oldest_active_age_seconds.toFixed(1) + " s alt";
 if (coverage) note += " · Obergrenze aus " + coverage.active_at_sequence + " sequenzgleichen aktiven Boards";
 if (stack?.conflicting_slots) note += " · " + stack.conflicting_slots + " widersprüchliche Slots aus der Zählung entfernt";
 if (stack?.unobserved_generation_ids) note += " · " + stack.unobserved_generation_ids + " unbeobachtete Gen.-IDs";
 $("pool-note").textContent = note;
 renderStackEntries();
}
function connection(text,style){$("connection").textContent=text;$("connection").className="pill "+style}
async function replayRender(){const token=++requestEpoch;try{const q=new URLSearchParams({match:selectedMatch});if(selectedRound)q.set("round",selectedRound);const s=await get("/api/v1/state?"+q);if(token!==requestEpoch)return;render(s);success();connection("Replay · offline","replay")}catch(e){if(token===requestEpoch)failure(e)}}
async function matchChanged(){selectedMatch=$("match").value;const token=++requestEpoch;try{const rounds=await get("/api/v1/rounds?"+new URLSearchParams({match:selectedMatch}));if(token!==requestEpoch)return;$("round").replaceChildren(...rounds.map(r=>{const op=el("option","",r.round+" – "+(resultNames[r.result]||r.result));op.value=r.round;return op}));if(rounds.length){$("round").value=rounds[rounds.length-1].round;selectedRound=$("round").value}else selectedRound=null;await replayRender()}catch(e){if(token===requestEpoch)failure(e)}}
async function setupReplay(){ $("replay-controls").hidden=false;const matches=await get("/api/v1/matches");if(!matches.length){render({mode:"replay",revision:0,player:null,note:"Keine Partien in dieser Datenbank für den Account"});connection("Keine Partien","replay");return}
 $("match").replaceChildren(...matches.map((m,i)=>{const o=el("option","",(m.player||"Match")+" · "+value(m.wins)+":"+value(m.losses)+(m.place?" · Platz "+m.place:"")+" (#"+(i+1)+")");o.value=m.id;return o}));$("match").addEventListener("change",matchChanged);$("round").addEventListener("change",()=>{selectedRound=$("round").value;replayRender()});await matchChanged()}
async function poll(){try{const started=performance.now();const state=await get("/api/v1/state");const apiMs=performance.now()-started;const h=state.capture_health;lastLiveState=state;if(state.revision!==revision){revision=state.revision;render(state)}renderCardStack(state,h,apiMs);renderStarter(state);renderRewards(state);success();const age=h.last_heartbeat?Math.max(0,(Date.now()-Date.parse(h.last_heartbeat))/1000):null;connection(age===null?"Warte auf GSI":age>15?"Heartbeat "+Math.round(age)+" s alt":"Live · "+h.packets+" Pakete",age===null||age>15?"replay":"live");
 $("status-note").textContent=(h.last_heartbeat?"Letzter Heartbeat: "+h.last_heartbeat:"Noch kein Paket")+" · "+h.invalid+" ungültig · "+h.errors+" Fehler"+(h.last_error?" · "+h.last_error:"")+(h.stats_enabled?" · SQLite aktiv":" · SQLite optional");
}catch(e){if(lastLiveState)renderCardStack(lastLiveState,lastLiveState.capture_health,null,true);failure(e)}finally{setTimeout(poll,LIVE_POLL_MS)}}
async function setup(){try{const h=await get("/api/v1/health");if(h.mode==="replay")await setupReplay();else await poll()}catch(e){failure(e);setTimeout(setup,1000)}}
setup();
