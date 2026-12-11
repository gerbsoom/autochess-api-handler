"""Read-only replay of recorded own states from the existing V3 SQLite schema."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from state_model import snapshot

class Replay:
    def __init__(self,path,catalog,account_id):
        self.path=Path(path).resolve()
        if not self.path.is_file():raise FileNotFoundError(self.path)
        self.catalog=catalog;self.account_id=account_id
        with closing(self.connect()) as db:
            db.execute("SELECT id,own_account FROM matches LIMIT 1").fetchone()
    def connect(self):
        # URI mode=ro prevents accidental changes to existing databases.
        return sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True)
    def matches(self):
        with closing(self.connect()) as db:
            rows=db.execute("""SELECT m.id,m.first_seen_utc,r.player_name,r.final_place,r.wins,r.losses
              FROM matches m LEFT JOIN player_results r ON r.match_id=m.id AND r.slot=m.own_slot
              WHERE m.own_account=? ORDER BY m.rowid DESC""",(self.account_id,)).fetchall()
        return [dict(zip(("id","date","player","place","wins","losses"),r)) for r in rows]
    def rounds(self,mid):
        with closing(self.connect()) as db:
            slot=self.slot(db,mid)
            rows=db.execute("""SELECT decided_battles,seq,observed_result,health,combat_duration
             FROM battle_results WHERE match_id=? AND slot=? ORDER BY seq""",(mid,slot)).fetchall()
        return [dict(zip(("round","result_seq","result","health","duration"),r)) for r in rows]
    def slot(self,db,mid):
        row=db.execute("SELECT own_slot FROM matches WHERE id=? AND own_account=?",(mid,self.account_id)).fetchone()
        if not row: raise KeyError("Match nicht gefunden")
        return row[0]
    def state(self,mid,round_number=None):
        with closing(self.connect()) as db:
            slot=self.slot(db,mid)
            if round_number is None:
                row=db.execute("SELECT max(seq) FROM snapshots WHERE match_id=? AND kind='public' AND slot=?",(mid,slot)).fetchone()
                bound=row[0]
                r=None
            else:
                r=db.execute("SELECT seq,observed_result,combat_duration,health FROM battle_results WHERE match_id=? AND slot=? AND decided_battles=? ORDER BY seq LIMIT 1",(mid,slot,round_number)).fetchone()
                if not r:raise KeyError("Runde nicht gefunden")
                bound=r[0]-1
            # At elimination the terminal public state often has no units.
            row=db.execute("""SELECT seq,payload,received_at_utc FROM snapshots
                WHERE match_id=? AND kind='public' AND slot=? AND seq<=?
                AND coalesce(json_array_length(payload,'$.units'),0)>0
                ORDER BY seq DESC LIMIT 1""",(mid,slot,bound)).fetchone()
            if not row:raise KeyError("Kein beobachtetes Spielfeld")
            seq,body,ts=row
            priv=db.execute("SELECT payload FROM snapshots WHERE match_id=? AND kind='private' AND slot=? AND seq=?",(mid,slot,seq)).fetchone()
        result=snapshot(self.catalog,json.loads(body),json.loads(priv[0]) if priv else None,
                        mode="replay",revision=seq,match_id=mid,observed_at=ts,
                        note="Letzter beobachteter eigener Zustand vor Ergebniswechsel; kein Kampf-Tick-Replay.")
        result["selected_round"]=round_number
        if r:result["round_result"]={"result":r[1],"duration":r[2],"health_after":r[3],"result_seq":r[0]}
        return result
