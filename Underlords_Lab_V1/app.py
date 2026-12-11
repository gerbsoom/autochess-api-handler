"""One local process: Flask (primary) or stdlib fallback, GSI + REST + static UI."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from import_catalog import CATALOG_PATH
from state_model import Catalog, ROOT
from collector_service import Capture
from replay import Replay

WEB=ROOT/"web"
STATIC={"/":("index.html","text/html; charset=utf-8"),
        "/app.js":("app.js","text/javascript; charset=utf-8"),
        "/style.css":("style.css","text/css; charset=utf-8")}

class Application:
    def __init__(self,args):
        self.catalog=Catalog()
        self.capture=Capture(self.catalog,args.account_id,args.raw_log,args.log,args.stats_db) if args.live else None
        self.replay=Replay(args.replay_db or ROOT/"demo.sqlite",self.catalog,args.account_id) if not args.live else None
    def dispatch(self,method,path,query,body=b""):
        def response(status,data):return status,"application/json; charset=utf-8",json.dumps(data,ensure_ascii=False).encode("utf-8")
        try:
            if method=="POST" and path=="/gsi":
                if not self.capture:return response(409,{"error":"Replay-Modus: GSI-Empfang deaktiviert."})
                status,data=self.capture.accept(body);return response(status,data)
            if method!="GET":return response(405,{"error":"Nicht erlaubte Methode"})
            if path in STATIC:
                name,mime=STATIC[path];return 200,mime,(WEB/name).read_bytes()
            if path=="/api/v1/health":
                return response(200,self.capture.health() if self.capture else {"mode":"replay","database":self.replay.path.name})
            if path=="/api/v1/catalog":return response(200,self.catalog.rows)
            if path=="/api/v2/catalog":
                return 200,"application/json; charset=utf-8",CATALOG_PATH.read_bytes()
            if path=="/api/v1/matches":
                return response(200,self.replay.matches() if self.replay else [])
            if path=="/api/v1/rounds":
                if not self.replay:return response(409,{"error":"Nur im Replay-Modus"})
                return response(200,self.replay.rounds(query.get("match","")))
            projection = {"/api/v2/card-stack": "card_stack", "/api/v2/starter": "starter",
                          "/api/v2/item-rewards": "item_rewards"}.get(path)
            if path == "/api/v1/state" or projection:
                if self.capture:
                    state = {**self.capture.live.current, "card_stack": self.capture.live.card_stack(),
                             "capture_health": self.capture.health(), "starter": self.capture.live.starter_state(),
                             "item_rewards": self.capture.live.item_rewards()}
                else:
                    mid=query.get("match")
                    if not mid:
                        matches=self.replay.matches()
                        if not matches:
                            if projection:return response(404,{"error":"Keine Partien gefunden"})
                            return response(200,{"mode":"replay","player":None,"revision":0,"note":"Keine Partien gefunden"})
                        mid=matches[0]["id"]
                    r=query.get("round")
                    state = self.replay.state(mid,int(r) if r else None)
                return response(200, state[projection] if projection else state)
            return response(404,{"error":"Endpunkt nicht gefunden"})
        except KeyError as e:return response(404,{"error":str(e)})
        except ValueError as e:return response(400,{"error":str(e)})
        except OSError as e:return response(500,{"error":str(e)})
    def close(self):
        if self.capture:self.capture.close()

def flask_app(core):
    from flask import Flask, request, Response
    app=Flask(__name__,static_folder=None)
    @app.route("/",defaults={"path":""},methods=["GET","POST"])
    @app.route("/<path:path>",methods=["GET","POST"])
    def route(path):
        status,mime,body=core.dispatch(request.method,"/"+path,request.args.to_dict(),request.get_data(cache=False) if request.method=="POST" else b"")
        return Response(body,status=status,content_type=mime,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
    return app

def serve_stdlib(core,port):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            url=urlsplit(self.path)
            query={k:v[-1] for k,v in parse_qs(url.query).items()}
            try:body=self.rfile.read(int(self.headers.get("Content-Length",0))) if self.command=="POST" else b""
            except ValueError:self.send_error(400);return
            status,mime,data=core.dispatch(self.command,url.path,query,body)
            self.send_response(status);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.end_headers()
            self.wfile.write(data)
        do_GET=handle_request
        do_POST=handle_request
        def log_message(self,fmt,*args):pass
    with HTTPServer(("127.0.0.1",port),Handler) as server:server.serve_forever()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument("--live",action="store_true",help="GSI aufnehmen (eigenes Dashboard)")
    mode.add_argument("--replay-db",type=Path,help="Vorhandene V3 SQLite-Datenbank read-only; standardmäßig Demo")
    p.add_argument("--port",type=int,default=8765)
    p.add_argument("--account-id",type=int,default=84741301)
    p.add_argument("--log",default="data/underlords.jsonl")
    p.add_argument("--raw-log",default="data/underlords_raw.jsonl")
    p.add_argument("--stats-db",help="Optional: vorhandene V3 Statistik-SQLite (nur Live)")
    p.add_argument("--stdlib",action="store_true",help="HTTP-Fallback ohne Flask")
    args=p.parse_args()
    if args.stats_db and not args.live:p.error("--stats-db nur mit --live")
    core=Application(args)
    print(f"Underlords Lab | {'LIVE EIGENANSICHT' if args.live else 'REPLAY'} | http://127.0.0.1:{args.port}/",flush=True)
    try:
        try:
            app=None if args.stdlib else flask_app(core)
        except ModuleNotFoundError as e:
            if e.name!="flask":raise
            print("Flask nicht installiert – verwende kompatiblen stdlib HTTP-Server. Für Flask: python -m pip install -r requirements.txt",flush=True)
            app=None
        if app:
            # One request at a time: SQLite connection and state remain in the same thread.
            app.run(host="127.0.0.1",port=args.port,debug=False,use_reloader=False,threaded=False)
        else:serve_stdlib(core,args.port)
    except KeyboardInterrupt:pass
    finally:core.close()
if __name__=="__main__":main()
