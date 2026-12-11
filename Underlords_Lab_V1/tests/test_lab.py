import base64, json, tempfile, unittest
from pathlib import Path
from collector_service import Capture
from state_model import Catalog
from replay import Replay
from raw_to_jsonl import convert
from app import Application
from argparse import Namespace

ROOT=Path(__file__).resolve().parents[1]
class LabTests(unittest.TestCase):
    def setUp(self):
        self.catalog=Catalog()
        self.replay=Replay(ROOT/"demo.sqlite",self.catalog,84741301)
    def test_rounds(self):
        m=self.replay.matches()[0]
        self.assertEqual((m["place"],m["wins"],m["losses"]),(3,5,4))
        rs=self.replay.rounds(m["id"])
        self.assertEqual(len(rs),9)
        for r in rs:
            s=self.replay.state(m["id"],r["round"])
            self.assertLess(s["revision"],r["result_seq"])
            self.assertEqual(s["player"]["persona_name"],"Desmodulu")
        self.assertEqual(rs[-1]["result"],"loss")
        self.assertEqual(rs[-1]["health"],0)
    def test_raw(self):
        with tempfile.TemporaryDirectory() as d:
            raw=Path(d)/"raw"; norm=Path(d)/"norm"; out=Path(d)/"out"
            c=Capture(self.catalog,84741301,raw,norm)
            b1=b'broken\x00'; b2=b'{ "block": [] }\n'
            self.assertEqual(c.accept(b1)[0],400)
            self.assertEqual(c.accept(b2)[0],200)
            lines=[json.loads(l) for l in raw.read_text().splitlines()]
            self.assertEqual([base64.b64decode(l["body"]) for l in lines],[b1,b2])
            self.assertEqual(lines[0]["capture_id"],lines[1]["capture_id"])
            self.assertEqual(convert(raw,out),(1,1))
            self.assertEqual(json.loads(out.read_text()),{"block":[]})
            c.close()
    def test_rest(self):
        core=Application(Namespace(live=False,replay_db=ROOT/"demo.sqlite",account_id=84741301))
        self.assertEqual(core.dispatch("GET","/",{})[0],200)
        self.assertEqual(core.dispatch("POST","/gsi",{},b"{}")[0],409)
        self.assertEqual(core.dispatch("GET","/api/v1/state",{})[0],200)
        self.assertEqual(core.dispatch("GET","/not-found",{})[0],404)
        core.close()

    def test_static_catalog(self):
        core = Application(Namespace(live=False, replay_db=ROOT / "demo.sqlite", account_id=84741301))
        self.addCleanup(core.close)
        status, _, body = core.dispatch("GET", "/api/v2/catalog", {})
        self.assertEqual(status, 200)
        catalog = json.loads(body)
        blade_mail = catalog["items"]["10124"]
        self.assertEqual(blade_mail["set_base"]["name_de"], "Klingenpanzer")
        self.assertEqual(blade_mail["set_base"]["tier"], 3)
        self.assertEqual(blade_mail["set_balance"]["tier"], 2)
        self.assertEqual(catalog["units"]["117"]["kind"], "placeable")
        self.assertEqual(catalog["units"]["117"]["name_de"], "Pappkamerad")
        self.assertIsNone(catalog["manifest"]["active_set"])
        status, _, body = core.dispatch("GET", "/api/v1/catalog", {})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["item"]["10124"], self.catalog.get("item", 10124))

if __name__=="__main__":unittest.main()
