import base64
import json
from argparse import Namespace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import Application
from card_stack import CardStackStore, ReplayPool
from measure_gsi import ShopTiming, action_latencies, read_timings


ROOT = Path(__file__).resolve().parents[1]
HERO = {"name_de": "Axt", "draft_tier": 5}
NOW = "2026-12-11T12:00:00+00:00"


def private(seq, generation, *ids):
    return {"player_slot": 1, "sequence_number": seq, "shop_generation_id": generation,
            "shop_units": [{"unit_id": ident} for ident in ids], "shop_locked": False}


def public(seq, account=7, slot=1, **fields):
    return {"player_slot": slot, "account_id": account, "sequence_number": seq,
            "health": 4, "wins": 0, "losses": 0, **fields}


def entry(stack, unit_id):
    return next(row for row in stack["entries"] if row["unit_id"] == unit_id)


class CardStackTests(unittest.TestCase):
    def test_action_marker_uses_first_generation_receipt_and_reports_mismatches(self):
        shop = ShopTiming()
        shop.record({3, 4}, datetime.fromisoformat("2026-12-11T12:00:00.500+00:00"), True)
        shop.record({3, 4, 6}, datetime.fromisoformat("2026-12-11T12:00:01.000+00:00"), True)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "markers.csv"
            path.write_text(
                "generation,action_at,visible_at\n"
                "3,2026-12-11T13:00:00.100+01:00,2026-12-11T13:00:00.750+01:00\n"
                "4,2026-12-11T12:00:00.550Z,\n"
                "5,2026-12-11T12:00:00.600Z,\n"
                "6,2026-12-11T12:00:00.700Z,2026-12-11T12:00:00.800Z\n",
                encoding="utf-8",
            )
            samples = list(action_latencies(path, shop))

        self.assertEqual(samples[0], (3, 400, 250, None))
        self.assertIn("vor der Aktionsmarke", samples[1][3])
        self.assertIn("kein passender Shop", samples[2][3])
        self.assertEqual(samples[3][:3], (6, 300, None))
        self.assertIn("vor dem GSI-Empfang", samples[3][3])

    def test_timing_counts_first_offers_per_packet_and_capture(self):
        first = {"private_player_state": private(10, 1, 1, 0, 0, 0, 0)}
        own = {"public_player_state": public(10, units=[])}
        later = [
            {"private_player_state": private(12, 3, 0, 1, 0, 0, 0)},
            {"private_player_state": private(13, 4, 0, 0, 1, 0, 0)},
        ]
        packets = [
            ("A", 1, 0, [first]),
            ("A", 2, 1, [own, first]),
            ("A", 3, 3, later),
            ("B", 1, 4, [first]),
        ]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "raw.jsonl"
            with path.open("w", encoding="utf-8") as file:
                for capture, index, seconds, states in packets:
                    body = json.dumps({"block": [{"data": states}]}).encode()
                    file.write(json.dumps({
                        "capture_id": capture, "packet_index": index,
                        "received_at_utc": f"2026-12-11T12:00:{seconds:02d}+00:00",
                        "body": base64.b64encode(body).decode(),
                    }) + "\n")
            capture_a, capture_b = read_timings(path, account_id=7)

        match_a, = capture_a.matches.values()
        match_b, = capture_b.matches.values()
        self.assertEqual(capture_a.intervals, [1000, 2000])
        self.assertEqual(capture_b.intervals, [])
        self.assertTrue(match_a.confirmed)
        self.assertFalse(match_b.confirmed)
        self.assertEqual({1, 3, 4}, match_a.generations)
        self.assertEqual(match_a.gaps, 1)
        self.assertEqual([1, 2], [count for _, count in match_a.batches])
        self.assertEqual(match_a.intervals(), [3000])

    def test_live_dispatch_counts_slots_in_every_frame_and_resets_per_match(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            app = Application(Namespace(live=True, account_id=7, raw_log=directory / "raw",
                                        log=directory / "log", stats_db=None))
            self.addCleanup(app.close)

            def push(*states):
                body = json.dumps({"block": [{"data": list(states)}]}).encode()
                self.assertEqual(app.dispatch("POST", "/gsi", {}, body)[0], 200)

            def stack():
                status, _, body = app.dispatch("GET", "/api/v2/card-stack", {})
                self.assertEqual(status, 200)
                return json.loads(body)

            first = private(9, 0, 1, 0, 1, 0, 0)
            push({"private_player_state": first})
            self.assertEqual(stack()["shop_status"], "unavailable")
            push({"public_player_state": public(11, units=[])},
                 {"public_player_state": public(11, account=8, slot=2)},
                 {"private_player_state": private(10, 0, 0, 0, 1, 0, 0)},
                 {"private_player_state": private(11, 1, 1, 0, 1, 0, 0)})
            timing = app.capture.health()
            self.assertIsNotNone(timing["shop_publish_ms"])
            self.assertGreaterEqual(timing["last_ingest_ms"], timing["shop_publish_ms"])
            push({"private_player_state": first})
            current = stack()
            self.assertEqual(current["observed_generations"], 2)
            self.assertEqual(entry(current, 1)["shop_appearances"], 4)
            self.assertEqual(entry(current, 1)["own_shop_slots"], 2)
            self.assertEqual(entry(current, 1)["pool_status"], "unknown")
            self.assertEqual([card and card["unit_id"] for card in current["shop"]["slots"]],
                             [1, None, 1, None, None])
            self.assertEqual(app.capture.health()["shop_publish_ms"], timing["shop_publish_ms"])
            push({"private_player_state": private(12, 1, 0, 0, 1, 0, 0)})
            self.assertEqual(entry(stack(), 1)["shop_appearances"], 4)
            self.assertFalse(stack()["holdings_in_sync"])

            foreign = private(13, 1, 2, 2, 2, 2, 2)
            foreign["player_slot"] = 2
            push({"private_player_state": foreign})
            rejected = stack()
            self.assertEqual(rejected["shop_status"], "unavailable")
            self.assertEqual(entry(rejected, 2)["shop_appearances"], 0)

            push({"public_player_state": public(8, units=[])},
                 {"public_player_state": public(8, account=9, slot=2)},
                 {"private_player_state": private(8, 0, 0, 1, 0, 0, 0)})
            self.assertNotEqual(stack()["match_id"], current["match_id"])
            self.assertEqual(entry(stack(), 1)["shop_appearances"], 1)

    def test_out_of_order_generations_and_conflicting_slot(self):
        store = CardStackStore({1: HERO})
        store.observe(private(12, 2, 1, 1, 0, 0, 0), NOW)
        store.observe(private(11, 1, 1, 0, 0, 0, 0), NOW)
        store.observe(private(13, 2, 2, 1, 0, 0, 0), NOW)
        stack = store.dto()
        self.assertEqual(stack["shop"].get("sequence"), 13)
        self.assertEqual(stack["conflicting_slots"], 1)
        self.assertEqual(entry(stack, 1)["shop_appearances"], 2)
        self.assertEqual(entry(stack, 2)["shop_appearances"], 0)

    def test_shop_absence_counts_observed_generations_and_keeps_three_star_offers(self):
        store = CardStackStore({1: HERO, 2: {"name_de": "Held 2", "draft_tier": 1}})
        store.observe(private(12, 4, 0, 2, 0, 0, 0), NOW)
        store.observe(private(10, 1, 1, 0, 0, 0, 0), NOW)
        store.observe(private(13, 5, 0, 2, 0, 0, 0), NOW)
        holdings = public(13, units=[{"unit_id": 2, "rank": 3, "unit_cap_cost": 1, "position": {"y": 1}}])
        stack = store.dto(holdings)
        self.assertEqual(stack["unobserved_generation_ids"], 2)
        seen = entry(stack, 1)
        self.assertEqual((seen["last_seen_generation"], seen["observed_generations_since_seen"], seen["own_shop_slots"]),
                         (1, 2, 0))
        maxed = entry(stack, 2)
        self.assertEqual((maxed["own_top_rank"], maxed["own_shop_slots"], maxed["pool_status"]), (3, 1, "unknown"))
        store.observe(private(14, 5, 0, 1, 0, 0, 0), NOW)
        conflicted = store.dto()
        self.assertEqual(entry(conflicted, 2)["last_seen_generation"], 4)
        self.assertEqual(conflicted["unobserved_generation_ids"], 2)

    def test_purchase_evidence_accepts_empty_sentinel_and_late_matching_board(self):
        hero = {"unit_id": 1, "rank": 1, "unit_cap_cost": 1, "position": {"y": -1}}
        first = private(10, 4, 1, 2, -1, -1, -1)
        first["shop_units"][0]["gold_cost"] = 5
        after = private(11, 4, -1, 2, -1, -1, -1)
        store = CardStackStore({1: HERO, 2: HERO})
        store.observe(after, NOW)
        store.observe_public(public(11, gold=2, units=[hero]))
        self.assertEqual(store.dto()["purchase_events"], [])
        store.observe(first, NOW)
        store.observe_public(public(10, gold=7, units=[]))
        store.observe(first, NOW)
        stack = store.dto()
        self.assertEqual([card and card["unit_id"] for card in stack["shop"]["slots"]],
                         [None, 2, None, None, None])
        self.assertEqual(entry(stack, 1)["inferred_purchases"], 1)
        self.assertEqual(stack["purchase_events"], [{
            "sequence": 11, "generation": 4, "slot": 1, "unit_id": 1,
            "gold_cost": 5, "merged_to_rank": None,
        }])

    def test_purchase_rejects_gaps_rerolls_and_unexplained_merges(self):
        hero = {"unit_id": 1, "rank": 1, "unit_cap_cost": 1, "position": {"y": 2}}
        first = private(10, 4, 1, -1, -1, -1, -1)
        first["shop_units"][0].update(gold_cost=5, will_combine_two_stars=True)
        for sequence, generation, gold, preview, inferred in (
            (11, 4, 2, True, 1), (12, 4, 2, True, 0), (11, 5, 2, True, 0),
            (11, 4, 3, True, 0), (11, 4, 2, False, 0),
        ):
            with self.subTest(sequence=sequence, generation=generation, gold=gold, preview=preview):
                store = CardStackStore({1: HERO})
                first["shop_units"][0]["will_combine_two_stars"] = preview
                store.observe(first, NOW)
                store.observe_public(public(10, gold=7, units=[hero]))
                store.observe(private(sequence, generation, -1, -1, -1, -1, -1), NOW)
                store.observe_public(public(sequence, gold=gold, units=[{**hero, "rank": 2}]))
                stack = store.dto()
                self.assertEqual(entry(stack, 1)["inferred_purchases"], inferred)
                if inferred:
                    self.assertEqual(stack["purchase_events"][0]["merged_to_rank"], 2)

    def test_replay_pool_requires_coverage_and_flags_contradiction(self):
        units = [{"unit_id": 1, "rank": rank, "unit_cap_cost": 1, "position": {"y": 1}}
                 for rank in [3, 3, 2]]
        heroes = {1: HERO}
        store = CardStackStore(heroes)
        pool = ReplayPool(heroes, 2, [(public(20, units=units), NOW)], 20, NOW)
        self.assertEqual(entry(store.dto(pool=pool), 1)["pool_status"], "partial")
        self.assertIsNone(entry(store.dto(pool=pool), 1)["scenario_remaining"])

        eliminated = public(18, slot=2, final_place=2, units=units)
        pool = ReplayPool(heroes, 2, [(public(20, units=units), NOW), (eliminated, NOW)], 20, NOW)
        row = entry(store.dto(pool=pool), 1)
        self.assertEqual((row["scenario_held"], row["scenario_remaining"], row["pool_status"]),
                         (10, 0, "model_exhausted"))
        store.observe(private(20, 1, 0, 0, 0, 1, 0), NOW)
        self.assertEqual(entry(store.dto(pool=pool), 1)["pool_status"], "conflict")

    def test_merge_prefers_gsi_and_only_infers_from_synchronized_knockout_board(self):
        hero = {"unit_id": 1, "unit_cap_cost": 1, "position": {"y": -1}}
        board = public(20, units=[{**hero, "rank": 1}, {**hero, "rank": 2}])
        store = CardStackStore({1: HERO})
        shop = private(20, 1, 1, 1, 1, -1, -1)
        shop["shop_units"][0]["will_combine_two_stars"] = True
        shop["shop_units"][2].update(will_combine_two_stars=False, will_combine_three_stars=False)
        store.observe(shop, NOW)
        dto = store.dto(board, knockout=True)
        self.assertEqual(entry(dto, 1)["own_nominal_copies"], 3)
        self.assertEqual([card and card["merge"] for card in dto["shop"]["slots"]],
                         [{"rank": 2, "source": "gsi"}, {"rank": 3, "source": "knockout_model"}, None, None, None])
        self.assertIsNone(store.dto(board)["shop"]["slots"][1]["merge"])
        self.assertIsNone(store.dto({**board, "sequence_number": 19}, knockout=True)["shop"]["slots"][1]["merge"])

    def test_replay_pool_splits_nominal_copies_across_own_and_other_players(self):
        hero = {"unit_id": 1, "unit_cap_cost": 1, "position": {"y": 2}}
        own = public(20, units=[{**hero, "rank": 3}])
        other = public(20, slot=2, units=[{**hero, "rank": 2}, {**hero, "rank": 1}])
        heroes = {1: HERO}
        pool = ReplayPool(heroes, 2, [(own, NOW), (other, NOW)], 20, NOW, own_slot=1)
        row = entry(CardStackStore(heroes).dto(own, pool, knockout=True), 1)
        self.assertEqual((row["scenario_held"], row["scenario_held_own"], row["scenario_held_other"],
                          row["scenario_other_holders"], row["scenario_remaining"]), (7, 4, 3, 1, 3))

    def test_pool_upper_bound_uses_paid_copies_only_at_matching_sequence(self):
        hero = {"unit_id": 1, "rank": 1, "gold_value": 5, "unit_cap_cost": 1, "position": {"y": 2}}
        starter = {**hero, "gold_value": 0}
        merged = {**hero, "rank": 2, "gold_value": 9}
        heroes = {1: {**HERO, "gold_cost": 5}}
        store = CardStackStore(heroes)
        store.observe(private(20, 1, -1, -1, -1, -1, -1), NOW)
        own = public(20, units=[hero, starter, {**hero, "unit_cap_cost": 0}])
        live = entry(store.dto(own), 1)
        self.assertEqual((live["paid_copies_lower_bound"], live["pool_copies_upper_bound"]), (1, 9))
        delayed = entry(store.dto({**own, "sequence_number": 19}), 1)
        self.assertIsNone(delayed["pool_copies_upper_bound"])

        older = public(19, slot=3, units=[merged])
        other = public(20, slot=2, units=[merged])
        retired = public(20, slot=4, final_place=4, units=[hero])
        replay = ReplayPool(heroes, 5, [(own, NOW), (other, NOW), (older, NOW), (retired, NOW)], 20, NOW)
        self.assertEqual(replay.coverage["recent_active"], 3)
        self.assertEqual(replay.coverage["active_at_sequence"], 2)
        partial = entry(store.dto(own, replay), 1)
        self.assertEqual((partial["paid_copies_lower_bound"], partial["pool_copies_upper_bound"]), (3, 7))
        self.assertIsNone(partial["scenario_remaining"])

    def test_shop_observation_overrules_zero_capacity_bound(self):
        hero = {"unit_id": 1, "rank": 1, "gold_value": 5, "unit_cap_cost": 1, "position": {"y": 2}}
        units = [{**hero, "rank": 3, "gold_value": 20}] * 2 + [{**hero, "rank": 2, "gold_value": 10}]
        store = CardStackStore({1: {**HERO, "gold_cost": 5}})
        state = public(20, units=units)
        store.observe(private(20, 1, 1, -1, -1, -1, -1), NOW)
        row = entry(store.dto(state), 1)
        self.assertEqual((row["paid_copies_lower_bound"], row["own_shop_slots"], row["pool_status"]), (10, 1, "conflict"))
        self.assertIsNone(row["pool_copies_upper_bound"])

    def test_replay_api_uses_selected_sequence(self):
        app = Application(Namespace(live=False, account_id=84741301, replay_db=ROOT / "demo.sqlite"))
        self.addCleanup(app.close)
        early_status, _, early_body = app.dispatch("GET", "/api/v2/card-stack", {"round": "1"})
        end_status, _, end_body = app.dispatch("GET", "/api/v2/card-stack", {"round": "9"})
        self.assertEqual((early_status, end_status), (200, 200))
        early, end = json.loads(early_body), json.loads(end_body)
        self.assertGreater(end["observed_generations"], early["observed_generations"])
        self.assertLess(early["holdings_sequence"], end["holdings_sequence"])
        self.assertIsNotNone(end["pool_coverage"])
        self.assertGreater(len(end["purchase_events"]), len(early["purchase_events"]))
        self.assertTrue(all(event["sequence"] <= early["holdings_sequence"] for event in early["purchase_events"]))
