"""Own item reward choices, including changes to the same reward after reroll."""


class ItemRewards:
    def __init__(self, catalog):
        self.catalog = catalog
        self.observations = {}
        self.latest_sequence = -1
        self.cached_history = None

    def observe(self, state):
        sequence = state["sequence_number"]
        self.latest_sequence = max(sequence, self.latest_sequence)
        reward = state.get("oldest_unclaimed_reward")
        if not isinstance(reward, dict):
            return
        ident = reward.get("reward_id")
        choices = reward.get("choices")
        if type(ident) is not int or ident <= 0 or not isinstance(choices, list) or not choices:
            return
        if not all(isinstance(choice, dict) and type(choice.get("item_id")) is int
                   and choice["item_id"] > 0 for choice in choices):
            return
        items = tuple((choice["item_id"], choice.get("available")) for choice in choices)
        if sequence not in self.observations:
            self.observations[sequence] = (ident, state.get("used_item_reward_reroll_this_round") is True, items)
            self.cached_history = None

    def dto(self, latest_public_sequence=None):
        if self.cached_history is None:
            self.cached_history = self.build_history()
        history = self.cached_history
        current = None
        if self.latest_sequence in self.observations and (
            latest_public_sequence is None or latest_public_sequence <= self.latest_sequence
        ):
            current = history[self.observations[self.latest_sequence][0]][-1]
        return {"current": current, "history": list(history.values())}

    def build_history(self):
        history = {}
        for sequence, (reward, reroll_used, slots) in sorted(self.observations.items()):
            ids = [ident for ident, _ in slots]
            waves = history.setdefault(reward, [])
            is_new = not waves or waves[-1]["ids"] != ids or (reroll_used and not waves[-1]["reroll_flag"])
            if is_new:
                waves.append({"reward_id": reward, "wave": len(waves) + 1, "sequence": sequence,
                              "ids": ids, "reroll_flag": reroll_used})
            waves[-1]["last_sequence"] = sequence
            waves[-1]["choices"] = [self.item(ident, available) for ident, available in slots]
        return history

    def item(self, ident, available):
        definitions = self.catalog.items.get(str(ident), {})
        variants = [
            {"set": key, "tier": value["tier"], "type": value["type"], "description_token": value["description_token"]}
            for key, value in definitions.items()
        ]
        name = next((value.get("name_de") or value.get("name_en") for value in definitions.values()), None)
        return {"id": ident, "name": name or self.catalog.get("item", ident)["name"],
                "available": available if isinstance(available, bool) else None, "variants": variants}
