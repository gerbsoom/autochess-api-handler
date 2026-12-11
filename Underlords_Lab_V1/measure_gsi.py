"""Measure arrival intervals and correlate recorded shop actions with GSI."""
import argparse
import base64
import csv
from dataclasses import dataclass, field
from datetime import datetime
from itertools import pairwise
import json
from math import ceil
from pathlib import Path
from statistics import median

from collector_service import parse_gsi_packet
from state_model import Catalog, LiveState


@dataclass
class ShopTiming:
    first_offer_at: dict[int, datetime] = field(default_factory=dict)
    batches: list[tuple[datetime, int]] = field(default_factory=list)
    confirmed: bool = False

    def record(self, generations, at, confirmed):
        added = generations - self.generations
        if added:
            self.first_offer_at.update(dict.fromkeys(added, at))
            self.batches.append((at, len(added)))
        self.confirmed |= confirmed

    @property
    def generations(self):
        return self.first_offer_at.keys()

    def intervals(self):
        return [(end - start).total_seconds() * 1000
                for (start, _), (end, _) in pairwise(self.batches) if end >= start]

    @property
    def gaps(self):
        if not self.generations:
            return 0
        return max(self.generations) - min(self.generations) + 1 - len(self.generations)


@dataclass
class CaptureTiming:
    live: LiveState | None
    last: tuple[int, datetime] | None = None
    intervals: list[float] = field(default_factory=list)
    matches: dict[str, ShopTiming] = field(default_factory=dict)
    skipped: int = 0

    def record(self, envelope):
        index = envelope["packet_index"]
        at = datetime.fromisoformat(envelope["received_at_utc"].replace("Z", "+00:00"))
        if self.last is not None and index == self.last[0] + 1 and at >= self.last[1]:
            self.intervals.append((at - self.last[1]).total_seconds() * 1000)
        self.last = (index, at)
        if self.live is None:
            return
        try:
            packet = parse_gsi_packet(base64.b64decode(envelope["body"], validate=True))
            meta = self.live.accept(packet, at.isoformat())
        except (ValueError, KeyError, TypeError, AttributeError):
            self.skipped += 1
            return
        session_id = meta["session_id"]
        if session_id is not None:
            timing = self.matches.setdefault(session_id, ShopTiming())
            timing.record(self.live.stack.generations.keys(), at, self.live.stack_public is not None)


def read_timings(path, account_id=None):
    captures = {}
    catalog = Catalog() if account_id is not None else None
    with path.open(encoding="utf-8-sig") as file:
        for line in file:
            envelope = json.loads(line)
            capture_id = envelope["capture_id"]
            if capture_id not in captures:
                captures[capture_id] = CaptureTiming(LiveState(catalog, account_id) if catalog else None)
            captures[capture_id].record(envelope)
    return list(captures.values())


def describe(samples, sample_name="Abstände"):
    if not samples:
        return "keine aufeinanderfolgenden Beobachtungen"
    ordered = sorted(samples)
    p95 = ordered[ceil(len(ordered) * 0.95) - 1]
    return (f"{len(ordered)} {sample_name} · min {ordered[0]:.0f} ms · "
            f"Median {median(ordered):.0f} ms · P95 {p95:.0f} ms")


def parse_marker_time(value):
    timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if timestamp.utcoffset() is None:
        raise ValueError("Zeitstempel muss eine Zeitzone enthalten")
    return timestamp


def action_latencies(path, shop):
    """Yield the measured stages or a reason an action cannot be matched."""
    generations = set()
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file)
        if not {"generation", "action_at"} <= set(rows.fieldnames or ()):
            raise ValueError("Marker-CSV benötigt generation und action_at")
        for line, row in enumerate(rows, 2):
            try:
                generation = int(row["generation"])
                if generation < 0 or generation in generations:
                    raise ValueError("Generation muss eindeutig und nichtnegativ sein")
                action_at = parse_marker_time(row["action_at"])
                visible = row.get("visible_at")
                visible_at = parse_marker_time(visible) if visible and visible.strip() else None
            except (ValueError, TypeError, AttributeError) as error:
                raise ValueError(f"Marker-CSV, Zeile {line}: {error}") from error
            generations.add(generation)
            received_at = shop.first_offer_at.get(generation)
            if received_at is None:
                yield generation, None, None, "kein passender Shop im Mitschnitt"
            elif received_at < action_at:
                yield generation, None, None, "GSI-Empfang liegt vor der Aktionsmarke"
            else:
                to_gsi = (received_at - action_at).total_seconds() * 1000
                if visible_at is not None and visible_at < received_at:
                    yield generation, to_gsi, None, "Browser-Marke liegt vor dem GSI-Empfang"
                else:
                    to_browser = (visible_at - received_at).total_seconds() * 1000 if visible_at else None
                    yield generation, to_gsi, to_browser, None


def print_actions(markers, matches):
    if len(matches) != 1:
        raise ValueError("Für Aktionsmarker ist genau eine bestätigte Partie mit Shop-Angeboten nötig")
    gsi_samples = []
    browser_samples = []
    total_samples = []
    for generation, to_gsi, to_browser, reason in action_latencies(markers, matches[0]):
        parts = [f"Generation {generation}"]
        if to_gsi is not None:
            gsi_samples.append(to_gsi)
            parts.append(f"Klick bis GSI {to_gsi:.0f} ms")
        if to_browser is not None:
            browser_samples.append(to_browser)
            total_samples.append(to_gsi + to_browser)
            parts.append(f"GSI bis Anzeige {to_browser:.0f} ms")
        if reason:
            parts.append(reason)
        print(" · ".join(parts))
    for label, samples in (("Klick bis GSI", gsi_samples), ("GSI bis Anzeige", browser_samples),
                           ("Klick bis Anzeige", total_samples)):
        if samples:
            print(f"{label} · {describe(samples, 'Messpaare')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw_log", type=Path)
    parser.add_argument("--account-id", type=int, help="evaluate new shop generations for this account")
    parser.add_argument("--markers", type=Path, help="CSV with generation,action_at and optional visible_at")
    args = parser.parse_args()
    if args.markers and args.account_id is None:
        parser.error("--markers benötigt --account-id")
    try:
        confirmed_matches = []
        for number, capture in enumerate(read_timings(args.raw_log, args.account_id), 1):
            print(f"Capture {number}, GSI-Pakete · {describe(capture.intervals)}")
            if args.account_id is None:
                continue
            matches = [timing for timing in capture.matches.values() if timing.confirmed and timing.generations]
            confirmed_matches.extend(matches)
            if not matches:
                print("  Kein eigener Shop mit bestätigter Account-Zuordnung")
            for match, timing in enumerate(matches, 1):
                bundled = sum(count > 1 for _, count in timing.batches)
                print(f"  Partie {match}, Shop · {len(timing.generations)} Generationen in "
                      f"{len(timing.batches)} Paketen · {bundled} Pakete mit mehreren neuen Generationen · "
                      f"{timing.gaps} nicht beobachtete IDs innerhalb der Spanne")
                print(f"  Pakete mit neuen Kartenreihen · {describe(timing.intervals())}")
            if capture.skipped:
                print(f"  {capture.skipped} ungültige Paketkörper übersprungen")
        if args.markers:
            print_actions(args.markers, confirmed_matches)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Messung fehlgeschlagen: {error}\n")


if __name__ == "__main__":
    main()
