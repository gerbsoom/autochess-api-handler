import json
from argparse import Namespace
from pathlib import Path
import unittest

from app import Application
from item_rewards import ItemRewards
from state_model import Catalog


ROOT = Path(__file__).resolve().parents[1]


def reward(sequence, choices, *, rerolled=False):
    return {"sequence_number": sequence,
            "used_item_reward_reroll_this_round": rerolled,
            "oldest_unclaimed_reward": {
                "reward_id": 1,
                "choices": [{"item_id": ident, "available": available} for ident, available in choices],
            }}


class ItemRewardTests(unittest.TestCase):
    def test_retains_slots_reroll_and_availability_without_repeating_waves(self):
        store = ItemRewards(Catalog())
        store.observe(reward(5, [(10109, True), (10106, True)]))
        store.observe(reward(8, [(10109, False), (10124, True)], rerolled=True))
        store.observe(reward(7, [(10109, False), (10106, True)]))
        dto = store.dto(8)
        first, second = dto["history"][0]
        self.assertFalse(first["choices"][0]["available"])
        self.assertEqual(second, dto["current"])
        self.assertEqual([x["id"] for x in second["choices"]], [10109, 10124])
        self.assertEqual({variant["tier"] for variant in second["choices"][1]["variants"]}, {2, 3})
        self.assertIsNone(store.dto(9)["current"])
        store.observe({"sequence_number": 10})
        self.assertIsNone(store.dto()["current"])

    def test_replay_item_endpoint(self):
        app = Application(Namespace(live=False, account_id=84741301, replay_db=ROOT / "demo.sqlite"))
        self.addCleanup(app.close)
        status, _, text = app.dispatch("GET", "/api/v2/item-rewards", {})
        self.assertEqual(status, 200)
        self.assertGreater(len(json.loads(text)["history"]), 0)
