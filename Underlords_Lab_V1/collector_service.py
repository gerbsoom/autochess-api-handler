"""Capture exact HTTP bodies before parsing, then reuse the existing V3 statistics collector."""
import base64
import json
from uuid import uuid4
from datetime import datetime, timezone
from pathlib import Path
from state_model import LiveState

def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

def append_json(path,data):
    with open(path,"a",encoding="utf-8",newline="\n") as f:
        f.write(json.dumps(data,ensure_ascii=False,separators=(",",":"))+"\n")

class Capture:
    def __init__(self,catalog,account,raw_log,log,stats_db=None):
        self.live=LiveState(catalog,account)
        self.raw_log=Path(raw_log);self.log=Path(log)
        if self.raw_log.resolve()==self.log.resolve():raise ValueError("Raw- und Normal-Log müssen getrennt sein")
        for p in (self.raw_log,self.log):p.parent.mkdir(parents=True,exist_ok=True)
        self.capture_id=uuid4().hex;self.count=0;self.invalid=0;self.errors=0;self.last_at=None;self.last_error=None
        self.stats=None
        if stats_db:
            from underlords_stats import Collector
            self.stats=Collector(stats_db,account)
    def accept(self,raw):
        at=now()
        # Persist first. Every body, including malformed JSON, is recoverable byte-for-byte.
        self.count+=1
        append_json(self.raw_log,{"received_at_utc":at,"packet_index":self.count,"capture_id":self.capture_id,
                    "body_encoding":"base64","body":base64.b64encode(raw).decode("ascii")})
        self.last_at=at
        try:
            packet=json.loads(raw)
            if not isinstance(packet,dict) or not isinstance(packet.get("block"),list):raise ValueError("GSI-Objekt mit block[] erwartet")
            if not all(isinstance(b,dict) and isinstance(b.get("data",[]),list)
                       and all(isinstance(d,dict) for d in b.get("data",[])) for b in packet["block"]):
                raise ValueError("Ungültige Blockstruktur")
        except (ValueError,TypeError,UnicodeError) as e:
            self.invalid+=1;self.last_error=str(e);return 400,{"ok":False,"error":"Ungültige GSI-Nachricht; Rohdaten gespeichert."}
        try:
            meta=self.live.accept(packet,at)
        except Exception as e:
            self.errors+=1;self.last_error=str(e)
            meta={"received_at_utc":at,"session_id":None,"error":str(e)}
        packet["_gsi"]=meta
        append_json(self.log,packet)
        if self.stats:
            try:self.stats.packet(packet,at,str(self.log))
            except Exception as e:
                self.stats.db.rollback();self.errors+=1;self.last_error=str(e)
        return 200,{"ok":True,"packet_index":self.count}
    def health(self):
        return {"mode":"live","packets":self.count,"invalid":self.invalid,"errors":self.errors,
                "last_heartbeat":self.last_at,"last_error":self.last_error,"stats_enabled":self.stats is not None}
    def close(self):
        if self.stats:self.stats.close()
