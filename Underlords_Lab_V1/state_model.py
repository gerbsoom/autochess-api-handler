"""Small, JSON-friendly state model; GSI coordinates are preserved."""
import csv
import json
from pathlib import Path
from card_stack import CardStackStore
from import_catalog import CATALOG_PATH
from item_rewards import ItemRewards
from starter import START_MAX_SEQUENCE, StarterStore
from underlords_gsi_debug import Debugger

ROOT = Path(__file__).resolve().parent
BOSSES = {1001:"Anessix", 1002:"Jull", 1003:"Enno", 1004:"Hobgen"}

class Catalog:
    def __init__(self, path=ROOT/"underlords_id_catalog.csv"):
        self.rows = {}
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter=";"):
                kind, ident = row["Typ"], int(row["ID"])
                name = row["Name (Arbeitsstand)"] or f"#{ident}"
                if kind == "unit": name = BOSSES.get(ident, name)
                if kind == "keyword" and ident == 44: name = "Druiden (Schamanen)"
                cost = row.get("Shop-Goldkosten", "")
                self.rows.setdefault(kind, {})[ident] = {
                    "id":ident, "name":name, "tier":int(cost) if cost.isdigit() else None,
                    "status":row["Namensstatus"], "keywords":row.get("Keyword-Kombinationen","")
                }
        static = json.loads(CATALOG_PATH.read_bytes())
        self.heroes = {int(ident): row for ident, row in static["units"].items() if row["kind"] == "hero"}
        self.keywords = {int(ident): row for ident, row in static["keywords"].items()}
        self.items = static["items"]
    def get(self, kind, ident):
        return self.rows.get(kind, {}).get(ident, {"id":ident,"name":f"#{ident}","tier":None,"status":"unbekannt"})

def snapshot(catalog, public=None, private=None, *, mode, revision, match_id=None, observed_at=None, note=None):
    if public is None:
        return {"mode":mode,"revision":revision,"match_id":match_id,"observed_at":observed_at,
                "player":None,"note":note or "Warte auf GSI-Nachrichten."}
    # Private shop only when it belongs to exactly this public state.
    if not private or private.get("player_slot") != public.get("player_slot") or private.get("sequence_number") != public.get("sequence_number"):
        private=None
    items=[]
    units=[]
    for i in public.get("item_slots", []):
        ident=i.get("item_id")
        if not ident: continue
        items.append({**catalog.get("item",ident),"slot":i.get("slot_index"),
                      "assigned_entindex":i.get("assigned_unit_entindex")})
    for u in public.get("units", []):
        ident=u.get("unit_id")
        pos=u.get("position", {})
        if not isinstance(pos.get("x"),int) or not isinstance(pos.get("y"),int):continue
        kind = "underlord" if ident in BOSSES else "object" if ident==127 or u.get("is_placeable_item") else "hero"
        units.append({**catalog.get("unit",ident),"kind":kind,"entindex":u.get("entindex"),
                      "rank":u.get("rank"),"x":pos["x"],"y":pos["y"],
                      "kills":u.get("kill_count"),"gold_value":u.get("gold_value"),
                      "alliances":[catalog.get("keyword",k) for k in u.get("keywords",[])],
                      "items":[i for i in items if i["assigned_entindex"] is not None and i["assigned_entindex"]==u.get("entindex")]})
    alliances=[]
    for a in public.get("synergies", []):
        alliances.append({**catalog.get("keyword",a.get("keyword")),
                          "count":a.get("unique_unit_count",0),"bench":a.get("bench_additional_unique_unit_count",0)})
    player={k:public.get(k) for k in ("player_slot","persona_name","sequence_number","wins","losses","health",
            "gold","level","net_worth","final_place","global_leaderboard_rank","combat_result","combat_duration",
            "board_unit_limit","underlord_selected_talents")}
    w,l=player["wins"],player["losses"]
    player["round_hint"]=w+l+1 if isinstance(w,int) and isinstance(l,int) and not player["final_place"] else None
    player.update({"board":[u for u in units if u["y"]>=0],"bench":[u for u in units if u["y"]==-1],
                   "items":items,"alliances":alliances,
                   "shop_available":private is not None,"shop":[{**catalog.get("unit",u["unit_id"]),
                           "cost":u.get("gold_cost"),"combine_two":u.get("will_combine_two_stars"),
                           "combine_three":u.get("will_combine_three_stars")}
                           for u in (private or {}).get("shop_units",[]) if u.get("unit_id",0)>0]})
    return {"mode":mode,"revision":revision,"match_id":match_id,"observed_at":observed_at,
            "note":note,"player":player}

class LiveState:
    """Use the V3 debugger's established session detection; never expose lobby peers."""
    def __init__(self,catalog,account_id):
        self.catalog=catalog;self.account_id=account_id;self.debugger=Debugger()
        self.revision=0;self.current=snapshot(catalog,mode="live",revision=0)
        self.stack = CardStackStore(catalog.heroes)
        self.starter = StarterStore(catalog.heroes, catalog.keywords)
        self.rewards = ItemRewards(catalog)
        self.stack_public = None

    def card_stack(self):
        if self.stack_public is None:
            return CardStackStore(self.catalog.heroes).dto()
        return self.stack.dto(self.stack_public, knockout=self.starter.knockout_observed)

    def starter_state(self):
        if self.stack_public is None:
            return StarterStore(self.catalog.heroes, self.catalog.keywords).dto()
        return self.starter.dto(closed=self.stack_public["sequence_number"] > START_MAX_SEQUENCE)

    def item_rewards(self):
        if self.stack_public is None:
            return {"current": None, "history": []}
        return self.rewards.dto(self.stack_public["sequence_number"])

    def accept(self,packet,at):
        meta=self.debugger.on_packet(packet,at,quiet=True)
        session_id = meta["session_id"]
        if session_id is None:
            self.stack_public = None
            return meta
        if self.stack.match_id != session_id:
            self.stack = CardStackStore(self.catalog.heroes, session_id)
            self.starter = StarterStore(self.catalog.heroes, self.catalog.keywords, session_id)
            self.rewards = ItemRewards(self.catalog)
        for private_state in self.debugger.new_private:
            self.stack.observe(private_state, at)
            self.starter.observe_private(private_state, at)
            self.rewards.observe(private_state)
        for public_state in self.debugger.new_public:
            if public_state.get("account_id") == self.account_id:
                self.starter.observe_public(public_state, at)
                self.stack.observe_public(public_state)
        pub=self.debugger.previous.get("public")
        priv=self.debugger.previous.get("private")
        self.stack_public = pub if pub and pub.get("account_id") == self.account_id else None
        if not pub or pub.get("account_id")!=self.account_id:
            # Do not expose a different slot/account even when packets are ambiguous.
            if self.current.get("player") is not None:
                self.revision+=1
                self.current=snapshot(self.catalog,mode="live",revision=self.revision,note="Eigener Account noch nicht bestätigt.")
            return meta
        old=self.current
        player=old.get("player") or {}
        signature=(meta["session_id"],pub["sequence_number"],priv.get("sequence_number") if priv else None)
        if getattr(self,"signature",None)!=signature or not player:
            self.signature=signature;self.revision+=1
            self.current=snapshot(self.catalog,pub,priv,mode="live",revision=self.revision,
                                  match_id=meta["session_id"],observed_at=at,
                                  note="Live: ausschließlich eigener Spieler. Runde aus Siegen/Niederlagen abgeleitet.")
        return meta
