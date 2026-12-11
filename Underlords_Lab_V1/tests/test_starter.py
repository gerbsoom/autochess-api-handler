import json
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import Application
from starter import StarterStore
from state_model import Catalog, LiveState


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "starter_reroll.json"


def public_start(board):
    return {
        **board, "player_slot": 1, "account_id": 7, "wins": 0, "losses": 0,
        "health": 4, "gold": 0,
        "units": [{**unit, "unit_cap_cost": 1, "position": {"x": index, "y": 2}}
                  for index, unit in enumerate(board["units"])],
    }


class StarterTests(unittest.TestCase):
    def setUp(self):
        catalog = Catalog()
        self.store = StarterStore(catalog.heroes, catalog.keywords)
        self.recorded = json.loads(FIXTURE.read_bytes())

    def test_recorded_reroll_live_dispatch(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            app = Application(Namespace(live=True, account_id=7, raw_log=path / "raw",
                                        log=path / "normalized", stats_db=None))
            self.addCleanup(app.close)
            private = self.recorded["private_states"]
            board = public_start(self.recorded["public_start_team"])

            def push(*states):
                body = json.dumps({"block": [{"data": list(states)}]}).encode()
                self.assertEqual(app.dispatch("POST", "/gsi", {}, body)[0], 200)

            def starter():
                status, _, body = app.dispatch("GET", "/api/v2/starter", {})
                self.assertEqual(status, 200)
                return json.loads(body)

            before = {**board, "sequence_number": 6, "units": []}
            push({"public_player_state": before}, {"private_player_state": {**private[0], "player_slot": 1}})
            self.assertEqual(starter()["waves"], [])

            push(*({"private_player_state": {**state, "player_slot": 1}} for state in private[1:]))
            self.assertEqual(starter()["status"], "offered")
            push({"public_player_state": board})
            state = starter()
            self.assertEqual([wave["sequence"] for wave in state["waves"]], [9, 10])
            self.assertEqual((state["selection"]["status"], state["selection"]["wave"], state["selection"]["option"]),
                             ("inferred", 2, 2))
            space = state["waves"][0]["options"][0]["outcome_space"]
            self.assertEqual((space["with_repeats"]["count"], space["without_repeats"]["count"]), (14190, 10660))
            self.assertEqual(len(space["with_repeats"]["examples"]), 3)
            dragon = space["alliance_model"]
            self.assertLess(dragon["with_repeats"], 14190)
            self.assertEqual(dragon["requirements"][0], {"id": 3, "minimum": 2, "verified_threshold": True})
            self.assertEqual(state["selection"]["model_fit"]["missing_alliances"], [])

            peer = {**before, "player_slot": 2, "account_id": 8}
            foreign = {**private[1], "sequence_number": 12, "player_slot": 2}
            push({"public_player_state": peer}, {"private_player_state": foreign})
            self.assertEqual(starter()["waves"], [])

    def test_advancing_own_start_does_not_reset_when_peer_identity_changes(self):
        state = LiveState(Catalog(), 7)
        original = {**self.recorded["private_states"][1], "player_slot": 1}
        after = {**self.recorded["private_states"][2], "player_slot": 1}
        public = {**public_start(self.recorded["public_start_team"]), "units": [], "sequence_number": 9}
        peer = {**public, "player_slot": 2, "account_id": 8}

        def packet(own, other, *private):
            return {"block": [{"data": [{"public_player_state": own}, {"public_player_state": other},
                                        *({"private_player_state": p} for p in private)]}]}

        state.accept(packet(public, peer, original), None)
        match = state.starter_state()["match_id"]
        mixed = state.accept(packet(public, peer, original, {**after, "player_slot": 2}), None)
        self.assertIsNone(mixed["session_id"])
        state.accept(packet({**public, "sequence_number": 10},
                            {**peer, "account_id": 9, "sequence_number": 10}, original, after), None)
        dto = state.starter_state()
        self.assertEqual(dto["match_id"], match)
        self.assertEqual([wave["sequence"] for wave in dto["waves"]], [9, 10])

    def test_pending_reroll_and_identical_fresh_offer(self):
        original = self.recorded["private_states"][1]
        self.store.observe_private(original, None)
        self.store.observe_private({**original, "sequence_number": 10,
                                    "used_turbo_bucket_reroll": True, "turbo_buckets": []}, None)
        pending = self.store.dto()
        self.assertEqual(pending["status"], "reroll_pending")
        self.assertEqual(len(pending["waves"]), 1)
        self.store.observe_public(public_start(self.recorded["public_start_team"]), None)
        self.assertEqual(self.store.dto()["selection"]["status"], "unknown")
        self.store.observe_private({**original, "sequence_number": 10,
                                    "used_turbo_bucket_reroll": True}, None)
        self.assertEqual(len(self.store.dto()["waves"]), 1)
        another = StarterStore(self.store.heroes, self.store.keywords)
        another.observe_private(original, None)
        another.observe_private({**original, "sequence_number": 10, "used_turbo_bucket_reroll": True}, None)
        self.assertEqual(len(another.dto()["waves"]), 2)

    def test_multiset_matching_and_ambiguity(self):
        reroll = self.recorded["private_states"][2]
        board = public_start(self.recorded["public_start_team"])
        options = [
            {"keywords": [18, 44], "unit_ids": [14, 14]},
            {"keywords": [18, 44], "unit_ids": [14, 25]},
            {"keywords": [18, 44], "unit_ids": [14, 30]},
        ]
        self.store.observe_private({**reroll, "turbo_buckets": options}, None)
        self.store.observe_public(board, None)
        result = self.store.dto()
        self.assertEqual(result["selection"]["status"], "ambiguous")
        self.assertIsNone(result["selection"]["option"])
        self.assertEqual(result["waves"][0]["options"][0]["outcome_space"]["without_repeats"]["count"], 0)
        unambiguous = StarterStore(self.store.heroes, self.store.keywords)
        unambiguous.observe_private({**reroll, "turbo_buckets": [*options[:2], reroll["turbo_buckets"][2]]}, None)
        unambiguous.observe_public(board, None)
        self.assertEqual(unambiguous.dto()["selection"]["option"], 2)

    def test_replay_starter_endpoint(self):
        app = Application(Namespace(live=False, account_id=84741301, replay_db=ROOT / "demo.sqlite"))
        self.addCleanup(app.close)
        status, _, body = app.dispatch("GET", "/api/v2/starter", {"round": "1"})
        self.assertEqual(status, 200)
        starter = json.loads(body)
        self.assertEqual(starter["status"], "closed")
        self.assertEqual(len(starter["waves"]), 1)
        self.assertEqual(starter["selection"]["status"], "inferred")
        self.assertEqual(starter["waves"][0]["options"][0]["historical_teams"]["sample"], 0)

    def test_historical_sample_counts_canonical_teams_and_respects_duplicate_anchors(self):
        state = self.recorded["private_states"][2]
        self.store.observe_private(state, None)
        history = ((14, 25, 30, 36, 5), (5, 36, 25, 14, 30), (8, 6, 9, 20, 32))
        option = self.store.dto(historical_teams=history)["waves"][0]["options"][1]
        self.assertEqual((option["historical_teams"]["sample"], option["historical_teams"]["matches"],
                          option["historical_teams"]["distinct"]), (3, 2, 1))
