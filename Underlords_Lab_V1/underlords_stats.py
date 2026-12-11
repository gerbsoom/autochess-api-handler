"""Offline/locally collected Knockout statistics from GSI JSONL (stdlib only).

Raw JSONL remains the source of truth. This collector only indexes matches
with a verified 8-human lobby and valid private starter offers. No live advice.
"""
import argparse
import collections
import csv
import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path


def canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(canon(obj).encode()).hexdigest()


def states(packet):
    for block in packet.get("block", []):
        for d in block.get("data", []):
            for kind in ("public", "private"):
                s = d.get(kind + "_player_state")
                if isinstance(s, dict) and isinstance(s.get("sequence_number"), int):
                    yield kind, s


def valid_offers(s):
    v = s.get("turbo_buckets", [])
    return (len(v) == 3 and all(
        len(x.get("keywords", [])) == len(x.get("unit_ids", [])) == 2
        and all(isinstance(i, int) and 0 < i < 1000
                for i in x["keywords"] + x["unit_ids"])
        for x in v))


def initial(s):
    return (0 <= s["sequence_number"] <= 25 and s.get("health") == 4
            and s.get("wins") == s.get("losses") == 0
            and s.get("final_place", 0) == 0)


SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog(kind TEXT, id INTEGER, name TEXT, metadata TEXT, PRIMARY KEY(kind,id));
CREATE TABLE IF NOT EXISTS matches(
 id TEXT PRIMARY KEY, own_slot INTEGER NOT NULL, own_account INTEGER NOT NULL,
 roster_json TEXT NOT NULL, first_seen_utc TEXT, source TEXT,
 initial_offer_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshots(
 match_id TEXT NOT NULL REFERENCES matches(id), kind TEXT NOT NULL,
 slot INTEGER NOT NULL, seq INTEGER NOT NULL, payload TEXT NOT NULL,
 payload_hash TEXT NOT NULL, received_at_utc TEXT,
 PRIMARY KEY(match_id,kind,slot,seq)
);
CREATE INDEX IF NOT EXISTS snapshot_hash ON snapshots(kind,slot,seq,payload_hash);
CREATE TABLE IF NOT EXISTS conflicts(
 match_id TEXT, kind TEXT, slot INTEGER, seq INTEGER, payload_hash TEXT,
 payload TEXT, received_at_utc TEXT,
 PRIMARY KEY(match_id,kind,slot,seq,payload_hash)
);
CREATE VIEW IF NOT EXISTS public_states AS
 SELECT match_id,slot,seq,received_at_utc,
 json_extract(payload,'$.account_id') AS account_id,
 json_extract(payload,'$.persona_name') AS player_name,
 json_extract(payload,'$.global_leaderboard_rank') AS leaderboard_rank,
 json_extract(payload,'$.rank_tier') AS rank_tier,
 json_extract(payload,'$.wins') AS wins,json_extract(payload,'$.losses') AS losses,
 json_extract(payload,'$.health') AS health,json_extract(payload,'$.gold') AS gold,
 json_extract(payload,'$.level') AS level,json_extract(payload,'$.net_worth') AS net_worth,
 NULLIF(json_extract(payload,'$.final_place'),0) AS final_place,
 json_extract(payload,'$.combat_result') AS combat_result,
 json_extract(payload,'$.combat_duration') AS combat_duration,
 json_extract(payload,'$.opponent_player_slot') AS opponent_slot,
 json_extract(payload,'$.underlord') AS underlord,
 payload FROM snapshots WHERE kind='public';
CREATE VIEW IF NOT EXISTS units AS
 SELECT p.match_id,p.slot,p.seq,json_extract(u.value,'$.unit_id') AS unit_id,
 json_extract(u.value,'$.entindex') AS entindex,json_extract(u.value,'$.rank') AS stars,
 json_extract(u.value,'$.position.x') AS x,json_extract(u.value,'$.position.y') AS y,
 json_extract(u.value,'$.unit_cap_cost') AS cap_cost,
 json_extract(u.value,'$.gold_value') AS gold_value,
 json_extract(u.value,'$.kill_count') AS kills,json_extract(u.value,'$.keywords') AS keywords,
 u.value AS payload FROM public_states p,json_each(p.payload,'$.units') u;
CREATE VIEW IF NOT EXISTS start_teams AS
 WITH candidates AS (
 SELECT p.match_id,p.slot,p.seq,p.account_id,p.player_name,
 json_group_array(json_extract(u.value,'$.unit_id')) AS unit_ids,
 json_group_array(json(u.value)) AS units_json,
 row_number() OVER(PARTITION BY p.match_id,p.slot ORDER BY p.seq) AS rn
 FROM public_states p,json_each(p.payload,'$.units') u
 WHERE p.seq<=25 AND p.wins=0 AND p.losses=0 AND p.health=4 AND p.gold=0
 AND json_extract(u.value,'$.unit_cap_cost')>0
 AND json_extract(u.value,'$.position.y')>=0
 AND COALESCE(json_extract(u.value,'$.is_placeable_item'),0)=0
 GROUP BY p.match_id,p.slot,p.seq
 HAVING count(*)=5 AND min(json_extract(u.value,'$.rank'))=1
 AND max(json_extract(u.value,'$.rank'))=1
 ) SELECT match_id,slot,seq,account_id,player_name,unit_ids,units_json FROM candidates WHERE rn=1;
CREATE VIEW IF NOT EXISTS start_offer_waves AS
 WITH valid AS (
 SELECT match_id,slot,seq,received_at_utc,
 json_extract(payload,'$.turbo_buckets') AS offers,
 COALESCE(json_extract(payload,'$.used_turbo_bucket_reroll'),0) AS reroll
 FROM snapshots WHERE kind='private'
 AND json_array_length(payload,'$.turbo_buckets')=3
 AND NOT EXISTS(SELECT 1 FROM json_each(payload,'$.turbo_buckets') t
 WHERE COALESCE(json_array_length(t.value,'$.keywords'),0)<>2
 OR COALESCE(json_array_length(t.value,'$.unit_ids'),0)<>2)
 ), dedup AS (
 SELECT *,row_number() OVER(PARTITION BY match_id,slot,offers,reroll ORDER BY seq) AS rn FROM valid
 ) SELECT match_id,slot,seq,received_at_utc,offers,reroll,
 row_number() OVER(PARTITION BY match_id ORDER BY seq) AS wave
 FROM dedup WHERE rn=1;
CREATE VIEW IF NOT EXISTS start_offers AS
 WITH options AS (
 SELECT w.match_id,w.slot,w.seq,w.wave,w.reroll,CAST(o.key AS INTEGER)+1 AS option,
 json_extract(o.value,'$.keywords[0]') AS alliance_1,
 json_extract(o.value,'$.keywords[1]') AS alliance_2,
 json_extract(o.value,'$.unit_ids[0]') AS hero_1,
 json_extract(o.value,'$.unit_ids[1]') AS hero_2,
 CASE WHEN t.seq IS NULL THEN NULL
 WHEN EXISTS(SELECT 1 FROM json_each(t.unit_ids) u WHERE u.value=json_extract(o.value,'$.unit_ids[0]'))
 AND EXISTS(SELECT 1 FROM json_each(t.unit_ids) u WHERE u.value=json_extract(o.value,'$.unit_ids[1]'))
 THEN 1 ELSE 0 END AS pair_in_team,
 max(w.wave) OVER(PARTITION BY w.match_id) AS last_wave
 FROM start_offer_waves w,json_each(w.offers) o
 LEFT JOIN start_teams t ON t.match_id=w.match_id AND t.slot=w.slot
 ), counted AS (
 SELECT *,sum(pair_in_team) OVER(PARTITION BY match_id,wave) AS hits FROM options
 ) SELECT match_id,slot,seq,wave,reroll,option,alliance_1,alliance_2,hero_1,hero_2,
 CASE WHEN wave<last_wave THEN 'rerolled'
 WHEN hits=1 AND pair_in_team=1 THEN 'inferred_selected'
 WHEN hits=1 THEN 'inferred_not_selected' ELSE 'unknown' END AS selection FROM counted;
CREATE VIEW IF NOT EXISTS start_review AS
 SELECT o.*,a.name AS alliance_1_name,b.name AS alliance_2_name,
 h.name AS hero_1_name,j.name AS hero_2_name,t.unit_ids AS chosen_team_ids,
 m.first_seen_utc,m.source
 FROM start_offers o JOIN matches m ON m.id=o.match_id
 LEFT JOIN start_teams t ON t.match_id=o.match_id AND t.slot=o.slot
 LEFT JOIN catalog a ON a.kind='keyword' AND a.id=o.alliance_1
 LEFT JOIN catalog b ON b.kind='keyword' AND b.id=o.alliance_2
 LEFT JOIN catalog h ON h.kind='unit' AND h.id=o.hero_1
 LEFT JOIN catalog j ON j.kind='unit' AND j.id=o.hero_2;
CREATE VIEW IF NOT EXISTS player_results AS
 WITH ranked AS (SELECT *,row_number() OVER(PARTITION BY match_id,slot ORDER BY seq DESC) AS rn FROM public_states)
 SELECT match_id,slot,account_id,player_name,leaderboard_rank,rank_tier,
 wins,losses,health,final_place,seq FROM ranked WHERE rn=1;
CREATE VIEW IF NOT EXISTS battle_results AS
 WITH transitions AS (
 SELECT *,lag(wins) OVER(PARTITION BY match_id,slot ORDER BY seq) AS prev_w,
 lag(losses) OVER(PARTITION BY match_id,slot ORDER BY seq) AS prev_l
 FROM public_states
 ) SELECT match_id,slot,seq,wins,losses,wins+losses AS decided_battles,
 health,combat_result,combat_duration,opponent_slot,
 CASE WHEN wins-prev_w=1 AND losses=prev_l THEN 'win'
 WHEN losses-prev_l=1 AND wins=prev_w THEN 'loss' ELSE 'gap' END AS observed_result
 FROM transitions WHERE wins>prev_w OR losses>prev_l;
CREATE VIEW IF NOT EXISTS item_slots AS
 SELECT p.match_id,p.slot,p.seq,json_extract(i.value,'$.slot_index') AS slot_index,
 json_extract(i.value,'$.item_id') AS item_id,
 json_extract(i.value,'$.assigned_unit_entindex') AS assigned_entindex
 FROM public_states p,json_each(p.payload,'$.item_slots') i;
CREATE VIEW IF NOT EXISTS private_shop AS
 SELECT s.match_id,s.slot,s.seq,json_extract(s.payload,'$.shop_generation_id') AS generation,
 CAST(u.key AS INTEGER) AS shop_slot,json_extract(u.value,'$.unit_id') AS unit_id,
 json_extract(u.value,'$.gold_cost') AS gold_cost,u.value AS payload
 FROM snapshots s,json_each(s.payload,'$.shop_units') u WHERE s.kind='private';
CREATE VIEW IF NOT EXISTS private_rewards AS
 SELECT s.match_id,s.slot,s.seq,json_extract(s.payload,'$.oldest_unclaimed_reward.reward_id') AS reward_id,
 json_extract(s.payload,'$.used_item_reward_reroll_this_round') AS reroll,
 json_extract(i.value,'$.item_id') AS item_id,json_extract(i.value,'$.available') AS available,i.value AS payload
 FROM snapshots s,json_each(s.payload,'$.oldest_unclaimed_reward.choices') i WHERE s.kind='private';
"""


class Collector:
    """Independent of legacy _gsi session IDs. Boundaries confirmed by own account,
    complete low-seq lobby + non-placeholder private offers. Keep a short backlog
    for packets in which old and new parties overlap. Never assign unverified
    private states using slot alone: require corresponding own public sequence.
    """
    def __init__(self, path, account_id):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self.account = int(account_id)
        # Names are optional; when present, retain the independent catalog.
        catalog = Path(__file__).with_name("underlords_id_catalog.csv")
        if catalog.exists():
            with catalog.open(encoding="utf-8-sig",newline="") as f:
                self.db.executemany("INSERT OR REPLACE INTO catalog VALUES(?,?,?,?)",(
                    (r["Typ"],int(r["ID"]),r["Name (Arbeitsstand)"],canon(r))
                    for r in csv.DictReader(f,delimiter=";")))
            self.db.commit()
        self.reset_input()
        self.seen_matches = set()

    def reset_input(self):
        self.mid = None
        self.roster = {}
        self.slot = None
        self.buffer = collections.deque(maxlen=32)
        self.pending_private = {}
        self.own_seqs = set()
        self.initial_signature = None
        self.candidate = None

    def _boundary(self, rows, timestamp, source):
        # A complete roster at the very beginning is a strong discriminator.
        low = {}
        for kind, s in rows:
            if kind == "public" and initial(s) and s.get("account_id", 0)>0:
                if s["player_slot"] in low and low[s["player_slot"]] != s["account_id"]:
                    return False
                low[s["player_slot"]] = s["account_id"]
        if len(low) == 8 and len(set(low.values())) == 8 and self.account in low.values():
            slot = next(k for k,v in low.items() if v == self.account)
            new_offer = any(k=="private" and s["player_slot"]==slot and
                            s["sequence_number"]<=25 and valid_offers(s) and
                            not s.get("used_turbo_bucket_reroll",False) and
                            digest([sorted(low.items()),s["turbo_buckets"]]) != self.initial_signature
                            for k,s in rows)
            if low != self.roster or self.mid is None or (new_offer and max(self.own_seqs,default=0)>64):
                self.candidate = (low,slot)
        if self.candidate is None:
            return False
        roster,slot = self.candidate
        # Valid first (not rerolled) wave, supported by current or buffered
        # low-seq own state. Identical roster+offer replays deduplicate.
        options = [s for kind,s in rows if kind=="private" and
                   s["player_slot"]==slot and s["sequence_number"]<=25 and
                   not s.get("used_turbo_bucket_reroll",False) and valid_offers(s)]
        if not options:
            return False
        offer = min(options,key=lambda s:s["sequence_number"])
        if not any(k=="public" and initial(s) and s.get("account_id")==self.account
                   and s["player_slot"]==slot for k,s in rows):
            # A retransmission may carry only private; a prior packet can
            # establish the matching own public state.
            if not any(k=="public" and initial(s) and s.get("account_id")==self.account
                       and s["player_slot"]==slot for rs,_,_ in self.buffer for k,s in rs):
                return False
        signature = digest([sorted(roster.items()),offer["turbo_buckets"]])
        if signature == self.initial_signature:
            self.candidate = None
            return False
        self.mid = signature
        self.initial_signature = signature
        self.roster = roster
        self.slot = slot
        self.candidate = None
        self.own_seqs = set()
        self.pending_private = {}
        self.db.execute("INSERT OR IGNORE INTO matches VALUES(?,?,?,?,?,?,?)",
                        (self.mid,slot,self.account,canon(roster),timestamp,source,
                         canon(offer["turbo_buckets"])))
        self.seen_matches.add(self.mid)
        # Revisit early snapshots from the new roster only. Old high-sequence
        # snapshots from accounts that occur in both parties are excluded.
        for rs,ts,_ in self.buffer:
            self._ingest(rs,ts,early=True)
        return True

    def _store(self, kind, s, timestamp):
        slot,q = s["player_slot"],s["sequence_number"]
        payload=canon(s); h=hashlib.sha256(payload.encode()).hexdigest()
        # Stale retransmissions across match boundaries: same exact state in
        # another match is ambiguous. A low-seq state in a confirmed new lobby
        # may legitimately be identical (e.g. empty board).
        if q>25 and self.db.execute(
            "SELECT 1 FROM snapshots WHERE kind=? AND slot=? AND seq=? AND payload_hash=? AND match_id<>? LIMIT 1",
            (kind,slot,q,h,self.mid)).fetchone():
            return False
        old=self.db.execute("SELECT payload_hash FROM snapshots WHERE match_id=? AND kind=? AND slot=? AND seq=?",
                            (self.mid,kind,slot,q)).fetchone()
        if old is None:
            self.db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?,?)",
                            (self.mid,kind,slot,q,payload,h,timestamp))
        elif old[0]!=h:
            self.db.execute("INSERT OR IGNORE INTO conflicts VALUES(?,?,?,?,?,?,?)",
                            (self.mid,kind,slot,q,h,payload,timestamp))
        return True

    def _ingest(self, rows, timestamp, early=False):
        if not self.mid:return
        for kind,s in rows:
            if kind!="public":continue
            q=s["sequence_number"]; slot=s["player_slot"]
            if self.roster.get(slot)!=s.get("account_id") or (early and q>25):continue
            stored=self._store(kind,s,timestamp)
            if stored and slot==self.slot:self.own_seqs.add(q)
        for kind,s in rows:
            if kind!="private" or s["player_slot"]!=self.slot:continue
            q=s["sequence_number"]
            if early and q>25:continue
            # Only exact public-sequence correspondence authorizes private assignment.
            if q in self.own_seqs:self._store(kind,s,timestamp)
            else:self.pending_private.setdefault(q,(s,timestamp))
        for q in self.own_seqs.intersection(self.pending_private):
            s,ts=self.pending_private.pop(q);self._store("private",s,ts)
        # Bound unpaired observations in memory; raw JSONL retains them.
        if len(self.pending_private)>512:
            for q in sorted(self.pending_private)[:-512]:self.pending_private.pop(q)

    def packet(self, packet, timestamp=None, source=None):
        rows=list(states(packet))
        timestamp=timestamp or packet.get("_gsi",{}).get("received_at_utc")
        self.buffer.append((rows,timestamp,source))
        # If a new lobby shares a slot/account with previous one, do not
        # absorb initial low-seq snapshots of the candidate into the old match.
        if self._boundary(rows,timestamp,source):
            self._ingest(rows,timestamp,early=True)
        elif self.candidate is not None:
            self._ingest([(k,s) for k,s in rows if s["sequence_number"]>25],timestamp)
        else:
            self._ingest(rows,timestamp)
        self.db.commit()

    def close(self):
        self.db.close()


def iter_inputs(paths):
    for path in paths:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                for n in z.namelist():
                    if n.lower().endswith(".jsonl"):
                        with z.open(n) as f:
                            yield str(path)+":"+n, f
        else:
            with open(path,"rb") as f:yield str(path),f


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs",nargs="+",help="JSONL or ZIP; overlaps deduplicated")
    p.add_argument("--db",default="underlords_stats.sqlite")
    p.add_argument("--account-id",type=int,required=True)
    a=p.parse_args()
    c=Collector(a.db,a.account_id)
    for source,f in iter_inputs(a.inputs):
        c.reset_input()
        for line in f:
            if line.strip():c.packet(json.loads(line),source=source)
    for view in ("matches","snapshots","conflicts","start_teams","start_offer_waves","start_offers","player_results","battle_results"):
        print(view,c.db.execute("SELECT count(*) FROM "+view).fetchone()[0])
    c.close()


if __name__=="__main__":
    main()
