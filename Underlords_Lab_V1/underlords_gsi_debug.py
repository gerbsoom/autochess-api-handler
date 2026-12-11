"""Underlords GSI: kleiner lokaler Listener + JSON-Diff, ohne Abhängigkeiten."""
import argparse
import json
import uuid
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

MISSING = object()


def diff(old, new, path=""):
    """Rekursiver JSON-Diff; auch neue/entfernte Felder und Listen."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            diff(old.get(key, MISSING), new.get(key, MISSING),
                 f"{path}.{key}" if path else key)
    elif isinstance(old, list) and isinstance(new, list):
        for i in range(max(len(old), len(new))):
            diff(old[i] if i < len(old) else MISSING,
                 new[i] if i < len(new) else MISSING, f"{path}[{i}]")
    elif type(old) is not type(new) or old != new:
        def fmt(v):
            return "<fehlt>" if v is MISSING else json.dumps(
                v, ensure_ascii=False, separators=(",", ":"))
        print(f"changed: {path or '<root>'} von {fmt(old)} nach {fmt(new)}")


def entries(packet):
    return [d for block in packet.get("block", []) for d in block.get("data", [])]


def own_snapshot(packet, slot=None):
    """Neuesten eigenen Public/Private-State je Paket herausholen."""
    data = entries(packet)
    private = [d["private_player_state"] for d in data
               if "private_player_state" in d]
    if slot is None and private:
        slots = {p["player_slot"] for p in private}
        if len(slots) == 1:
            slot = next(iter(slots))
    if slot is None:
        return None

    def latest(states):
        return max(states, key=lambda s: s.get("sequence_number", -1),
                   default=None)

    priv = latest([p for p in private if p.get("player_slot") == slot])
    pub = latest([d["public_player_state"] for d in data
                  if "public_player_state" in d
                  and d["public_player_state"].get("player_slot") == slot])
    if pub is None and priv is None:
        return None
    return {"slot": slot, "public": pub, "private": priv}


def debug_packet(packet, slot=None):
    """Nur den eigenen Spieler anzeigen, keine Gegnerdaten."""
    own = own_snapshot(packet, slot)
    if own is None:
        print("DEBUG: Kein eigener Spielerzustand im Paket gefunden.")
        return None

    pub = own["public"]
    priv = own["private"] or {}
    if pub is None:
        print(f"DEBUG: Slot {own['slot']} – kein eigener Public-State im Paket.")
        return own

    # In den bisherigen Logs fehlt ein echtes Rundenfeld.
    rnd = priv.get("round_number", pub.get("round_number"))
    wins, losses = pub.get("wins"), pub.get("losses")
    round_text = str(rnd) if rnd is not None else "unbekannt"
    if rnd is None and isinstance(wins, int) and isinstance(losses, int):
        round_text += f" (S+N={wins + losses}, Folgerunde ca. {wins + losses + 1})"
    print(f"DEBUG: Slot {own['slot']} | Runde: {round_text} | "
          f"Gold: {pub.get('gold', '?')} | Seq: {pub.get('sequence_number', '?')}")

    for u in pub.get("units", []):
        rank = u.get("rank")
        if isinstance(rank, int) and rank > 1 and u.get("unit_cap_cost", 0) > 0 and not u.get("is_placeable_item"):
            pos = u.get("position", {})
            location = "Bank" if pos.get("y") == -1 else f"Feld {pos.get('x', '?')},{pos.get('y', '?')}"
            print(f"  Einheit #{u.get('unit_id', '?')} | {rank} Sterne | {location}")
    return own


def comparable(own):
    """Stabile Identität statt wechselnder Listenpositionen."""
    result = {}
    for kind in ("public", "private"):
        if own.get(kind) is None:
            continue
        state = {k: v for k, v in own[kind].items()
                 if k not in ("sequence_number", "player_loadout", "account_id")}
        for field, identity in (("units", "entindex"), ("item_slots", "slot_index")):
            values = state.get(field)
            if isinstance(values, list) and all(isinstance(v, dict) and identity in v for v in values):
                if len({v[identity] for v in values}) == len(values):
                    state[field] = {str(v[identity]): v for v in values}
        result[kind] = state
    return result


def seq(s):
    return s.get("sequence_number", -1)


def round_hint(s):
    if s and isinstance(s.get("wins"), int) and isinstance(s.get("losses"), int):
        return s["wins"] + s["losses"] + 1
    return None


class Debugger:
    def __init__(self):
        self.slot = None
        self.session_id = None
        self.packet_index = 0
        self.roster = {}
        self.previous = {}
        self.history = {"public": {}, "private": {}}
        self.offers = {}
        self.items = {}
        self.sessions = []

    def reset(self, slot, roster, reason):
        self.slot = slot
        self.session_id = uuid.uuid4().hex
        self.roster = roster.copy()
        self.previous = {}
        self.history = {"public": {}, "private": {}}
        self.offers = {}
        self.items = {}
        self.sessions.append(self.session_id)
        return {"kind": "session_start", "reason": reason, "slot": slot}

    def on_packet(self, packet, received_at=None, quiet=False):
        self.new_public = []
        self.new_private = []
        self.packet_index += 1
        data = entries(packet)
        public = [d["public_player_state"] for d in data if "public_player_state" in d]
        private = [d["private_player_state"] for d in data if "private_player_state" in d]
        slots = {s.get("player_slot") for s in private} - {None}
        if len(slots) > 1:
            return self.metadata(received_at, [{"kind": "mixed_private_slots"}], quiet, unassigned=True)
        slot = next(iter(slots)) if len(slots) == 1 else self.slot
        roster = {}
        for s in sorted(public, key=seq):
            identity = s.get("account_id") or s.get("bot_persona_name")
            if identity:
                roster[s.get("player_slot")] = identity
        conflicts = sum(self.roster[k] != v for k, v in roster.items() if k in self.roster)
        first = any(seq(s) <= 64 and s.get("shop_generation_id", 99) <= 2
                    and s.get("turbo_buckets") for s in private)
        initial = any(s.get("player_slot") == slot and s.get("wins") == 0
                      and s.get("losses") == 0 and s.get("health") == 4
                      and seq(s) <= 64 for s in public)
        old = self.previous.get("public", {})
        terminal = old.get("final_place", 0) > 0 or old.get("health") == 0
        previous_private = self.previous.get("private")
        continuing_start = (
            slot == self.slot and not terminal and initial and previous_private is not None
            and bool(old.get("account_id")) and private
            and max(seq(s) for s in private) > seq(previous_private)
            and any(s.get("player_slot") == slot and s.get("account_id") == old["account_id"]
                    and seq(old) < seq(s) <= 64 for s in public)
        )
        # A low sequence alone is NOT a reset: old snapshots are retransmitted.
        events = []
        if self.session_id is None and slot is not None:
            events.append(self.reset(slot, roster, "first_observation"))
        elif continuing_start:
            # A late opponent identity can update the roster while our own start advances.
            pass
        elif slot is not None and (first or initial) and (conflicts >= 1 or slot != self.slot):
            events.append(self.reset(slot, roster, "new_lobby_and_start"))
        elif first and initial and terminal and any(
                seq(s) not in self.history["private"] or self.history["private"][seq(s)] != s
                for s in private if seq(s) <= 64 and s.get("turbo_buckets")):
            events.append(self.reset(slot, roster, "terminal_then_new_start"))
        elif (slot != self.slot or conflicts) and self.session_id is not None:
            # Unknown boundary; keep raw packet, do not mix histories.
            events.append({"kind": "ambiguous_lobby", "slot": slot, "roster_conflicts": conflicts})
            return self.metadata(received_at, events, quiet, unassigned=True)
        if self.slot is None:
            return self.metadata(received_at, events, quiet, unassigned=True)
        self.roster.update(roster)

        new = {"public": [], "private": []}
        for kind, states in (("public", public), ("private", private)):
            for s in sorted(states, key=seq):
                if s.get("player_slot") != self.slot or seq(s) < 0:
                    continue
                q = seq(s)
                previous = self.history[kind].get(q)
                if previous is not None:
                    if previous != s:
                        events.append({"kind": "sequence_conflict", "state": kind, "seq": q})
                    continue
                self.history[kind][q] = s
                new[kind].append(s)

        self.new_public = new["public"]
        self.new_private = new["private"]
        for s in self.new_private:
            reward = s.get("oldest_unclaimed_reward") or {}
            choices = [c["item_id"] for c in reward.get("choices", [])
                       if isinstance(c, dict) and c.get("available", True) and c.get("item_id", 0) > 0]
            if choices:
                key = (reward.get("reward_id"), tuple(choices))
                if key not in self.offers:
                    q = seq(s)
                    pub = max((p for n, p in self.history["public"].items() if n <= q),
                              key=seq, default=None)
                    offer = {"kind": "item_offer", "seq": q, "round_hint": round_hint(pub),
                             "reward_id": reward.get("reward_id"), "choices": choices,
                             "reroll": bool(s.get("used_item_reward_reroll_this_round"))}
                    self.offers[key] = offer
                    events.append(offer)

        for s in new["public"]:
            for item in s.get("item_slots", []):
                item_id = item.get("item_id", 0)
                key = (item.get("slot_index"), item_id)
                if not item_id or key in self.items:
                    continue
                q = seq(s)
                candidates = [o for o in self.offers.values() if o["seq"] <= q
                              and item_id in o["choices"] and o["round_hint"] == round_hint(s)]
                offer = max(candidates, key=lambda o: o["seq"], default=None)
                event = {"kind": "item_acquired", "seq": q, "round_hint": round_hint(s),
                         "slot_index": key[0], "item_id": item_id,
                         "reward_id": offer["reward_id"] if offer else None}
                self.items[key] = event
                events.append(event)

        # Only newer snapshots enter the live console diff. Historical ones stay in raw data.
        own = {"slot": self.slot, "public": None, "private": None}
        for kind in ("public", "private"):
            current = max(new[kind], key=seq, default=None)
            previous = self.previous.get(kind)
            if current is None or (previous is not None and seq(current) <= seq(previous)):
                continue
            if previous is not None and not quiet:
                diff(comparable({kind: previous}), comparable({kind: current}))
            self.previous[kind] = current
            own[kind] = current
        if not quiet and any(own[k] is not None for k in ("public", "private")):
            # Use newest cached state rather than a stale state from this packet.
            debug_packet({"block": [{"data": [
                {kind + "_player_state": state} for kind, state in self.previous.items()
            ]}]}, self.slot)
        return self.metadata(received_at, events, quiet)

    def metadata(self, received_at, events, quiet, unassigned=False):
        result = {"received_at_utc": received_at, "packet_index": self.packet_index,
                  "session_id": None if unassigned else self.session_id, "events": events}
        if not quiet:
            for event in events:
                print(f"{received_at or 'Zeit unbekannt'} | {event['kind']}: "
                      + json.dumps(event, ensure_ascii=False))
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", nargs="*", help="JSONL-Dateien oder ZIP mit JSONL-Dateien")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--log", default="underlords.jsonl")
    parser.add_argument("--quiet", action="store_true", help="Nur Daten speichern, keine Live-Diffs (Ranked)")
    parser.add_argument("--stats-db", help="Optionale lokale SQLite-Statistik (nur bestätigte Knockout-Partien)")
    parser.add_argument("--account-id", type=int, help="Eigene Steam-Account-ID (GSI, nicht SteamID64)")
    args = parser.parse_args()
    if args.stats_db and not args.account_id:
        parser.error("--stats-db benötigt --account-id")
    collector = None
    if args.stats_db:
        from underlords_stats import Collector
        collector = Collector(args.stats_db, args.account_id)
    debugger = Debugger()

    def collect(packet, timestamp, source):
        if collector is not None:
            try:
                collector.packet(packet, timestamp, source)
            except Exception as e:
                collector.db.rollback()
                print(f"{timestamp or 'Zeit unbekannt'} | Statistik-Fehler: {e}", flush=True)


    def replay(stream, source):
        if collector is not None:
            collector.reset_input()
        for line in stream:
            if not line.strip():
                continue
            packet = json.loads(line)
            timestamp = packet.get("_gsi", {}).get("received_at_utc")
            if not args.quiet:
                print(f"\n--- Paket {debugger.packet_index + 1} | {timestamp or 'Zeit unbekannt'} ---")
            debugger.on_packet(packet, timestamp, args.quiet)
            collect(packet, timestamp, source)

    if args.replay:
        for path in args.replay:
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as archive:
                    for name in archive.namelist():
                        if name.lower().endswith(".jsonl"):
                            with archive.open(name) as f:
                                replay(f, path + ":" + name)
            else:
                with open(path, encoding="utf-8") as f:
                    replay(f, path)
        print(f"Replay: {debugger.packet_index} Pakete, {len(debugger.sessions)} erkannte Sessions")
        if collector is not None:
            collector.close()
        return

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            try:
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                packet = json.loads(raw)
                if not isinstance(packet, dict):
                    raise ValueError("JSON-Objekt erwartet")
            except (ValueError, KeyError, TypeError):
                self.send_error(400, "Invalid JSON")
                return

            if not args.quiet:
                print(f"\n{received_at} | JSON received: {len(raw)} Bytes", flush=True)
            try:
                packet["_gsi"] = debugger.on_packet(packet, received_at, args.quiet)
            except Exception as e:
                packet["_gsi"] = {"received_at_utc": received_at, "session_id": None,
                                  "error": str(e)}
                print(f"{received_at} | DEBUG-Fehler: {e}", flush=True)

            with open(args.log, "a", encoding="utf-8") as f:
                f.write(json.dumps(packet, ensure_ascii=False) + "\n")

            collect(packet, received_at, args.log)

            self.send_response(200)
            self.end_headers()

        def log_message(self, fmt, *args):
            pass

    print(f"GSI-Listener: http://127.0.0.1:{args.port}/gsi | Log: {args.log}")
    print("Matchwechsel automatisch erkennen; Ranked-Aufzeichnung empfohlen mit --quiet.")
    try:
        with HTTPServer(("127.0.0.1", args.port), Handler) as server:
            server.serve_forever()
    except KeyboardInterrupt:
        print("\nBeendet.")
    finally:
        if collector is not None:
            collector.close()


if __name__ == "__main__":
    main()
