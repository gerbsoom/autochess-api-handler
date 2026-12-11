"""Observed Knockout starter history and a conditional combination space."""
from collections import Counter
from itertools import combinations, combinations_with_replacement, islice
from math import comb


START_MAX_SEQUENCE = 25
START_TEAM_SIZE = 5


def positive_pair(values):
    return isinstance(values, list) and len(values) == 2 and all(
        type(ident) is int and ident > 0 for ident in values
    )


def options_from(state):
    buckets = state.get("turbo_buckets")
    if not isinstance(buckets, list) or len(buckets) != 3:
        return None
    if not all(isinstance(bucket, dict) and positive_pair(bucket.get("keywords"))
               and positive_pair(bucket.get("unit_ids")) for bucket in buckets):
        return None
    return tuple((tuple(bucket["unit_ids"]), tuple(bucket["keywords"])) for bucket in buckets)


def observed_team(state):
    if (state.get("wins"), state.get("losses"), state.get("health"), state.get("gold")) != (0, 0, 4, 0):
        return None
    if not isinstance(state.get("units"), list):
        return None
    board = [unit for unit in state["units"]
             if type(unit.get("unit_cap_cost")) is int and unit["unit_cap_cost"] > 0
             and type((unit.get("position") or {}).get("y")) is int and unit["position"]["y"] >= 0
             and not unit.get("is_placeable_item")]
    if len(board) != START_TEAM_SIZE or not all(
        unit.get("rank") == 1 and type(unit.get("unit_id")) is int and unit["unit_id"] > 0 for unit in board
    ):
        return None
    return tuple(unit["unit_id"] for unit in board)


def outcome_space(pool, anchors):
    if not all(ident in pool for ident in anchors):
        return {"status": "unknown"}
    open_slots = START_TEAM_SIZE - len(anchors)
    remaining = tuple(ident for ident in pool if ident not in anchors)
    distinct_anchors = len(set(anchors)) == len(anchors)
    repeated = combinations_with_replacement(pool, open_slots)
    distinct = combinations(remaining, open_slots) if distinct_anchors else ()
    return {
        "status": "hypothetical",
        "candidate_rule": "catalog_gold_1_to_3",
        "alliance_filters_applied": False,
        "open_slots": open_slots,
        "with_repeats": {
            "count": comb(len(pool) + open_slots - 1, open_slots),
            "possible_extra_ids": pool,
            "guaranteed_extra_ids": pool if len(pool) == 1 else (),
            "examples": [sorted((*anchors, *extra)) for extra in islice(repeated, 3)],
        },
        "without_repeats": {
            "count": comb(len(remaining), open_slots) if distinct_anchors else 0,
            "possible_extra_ids": remaining if distinct_anchors and len(remaining) >= open_slots else (),
            "guaranteed_extra_ids": remaining if distinct_anchors and len(remaining) == open_slots else (),
            "examples": [sorted((*anchors, *extra)) for extra in islice(distinct, 3)],
        },
    }


class StarterStore:
    def __init__(self, heroes, keywords, match_id=None):
        self.heroes = heroes
        self.keywords = keywords
        self.match_id = match_id
        self.pool = tuple(sorted(ident for ident, hero in heroes.items() if hero.get("gold_cost") in (1, 2, 3)))
        self.private = {}
        self.team = None

    def observe_private(self, state, received_at):
        sequence = state["sequence_number"]
        if 0 <= sequence <= START_MAX_SEQUENCE and (
            "turbo_buckets" in state or state.get("used_turbo_bucket_reroll") is True
        ):
            self.private.setdefault(sequence, (options_from(state), state.get("used_turbo_bucket_reroll"), received_at))

    def observe_public(self, state, received_at):
        sequence = state["sequence_number"]
        if 0 <= sequence <= START_MAX_SEQUENCE and (self.team is None or sequence < self.team[0]):
            team = observed_team(state)
            if team is not None:
                self.team = (sequence, received_at, team)

    def dto(self, closed=False):
        waves = []
        used_reroll = False
        pending = False
        for sequence, (options, reroll, received_at) in sorted(self.private.items()):
            if self.team is not None and sequence >= self.team[0]:
                break
            if reroll is True and not used_reroll:
                used_reroll = pending = True
            if options is None or (used_reroll and reroll is False):
                continue
            if waves and not pending and options == waves[-1]["signature"]:
                continue
            pending = False
            waves.append({
                "number": len(waves) + 1, "sequence": sequence, "received_at": received_at,
                "rerolled": used_reroll, "signature": options,
                "options": [
                    {"number": index, "anchors": [self.hero(ident) for ident in anchors],
                     "alliances": [{"id": ident, "name": self.keywords.get(ident, {}).get("name_de") or f"#{ident}"}
                                   for ident in keywords],
                     "outcome_space": outcome_space(self.pool, anchors)}
                    for index, (anchors, keywords) in enumerate(options, 1)
                ],
            })

        selection = None
        if self.team is not None:
            sequence, received_at, team = self.team
            wave = waves[-1] if waves and not pending else None
            held = Counter(team)
            matches = [index for index, (anchors, _) in enumerate(wave["signature"], 1)
                       if Counter(anchors) <= held] if wave else []
            selection = {
                "sequence": sequence, "received_at": received_at, "team": [self.hero(ident) for ident in team],
                "wave": wave["number"] if wave else None,
                "option": matches[0] if len(matches) == 1 else None,
                "status": "inferred" if len(matches) == 1 else "ambiguous" if matches else "unknown",
            }
        status = "closed" if closed or selection is not None else "reroll_pending" if pending else "offered" if waves else "waiting"
        for wave in waves:
            del wave["signature"]
        return {
            "match_id": self.match_id, "status": status, "waves": waves,
            "awaiting_reroll_offer": pending, "selection": selection,
        }

    def hero(self, ident):
        hero = self.heroes.get(ident, {})
        return {"id": ident, "name": hero.get("name_de") or hero.get("name_en") or f"#{ident}",
                "tier": hero.get("gold_cost")}
