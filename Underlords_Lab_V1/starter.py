"""Observed Knockout starter history and a conditional combination space."""
from collections import Counter
from functools import lru_cache
from itertools import combinations, combinations_with_replacement, islice
from math import comb


START_MAX_SEQUENCE = 25
START_TEAM_SIZE = 5
KNOWN_FIRST_TIER = {3: 2, 50: 1}


@lru_cache(maxsize=256)
def modeled_completions(pool, anchors, filters):
    examples = []
    counts = Counter()
    total = distinct = 0
    anchored = frozenset(anchors)
    criteria = [(minimum, frozenset(members)) for minimum, members in filters]
    for extra in combinations_with_replacement(pool, START_TEAM_SIZE - len(anchors)):
        names = anchored.union(extra)
        if any(len(names & members) < minimum for minimum, members in criteria):
            continue
        total += 1
        distinct += len(names) == START_TEAM_SIZE
        counts.update(set(extra))
        if len(examples) < 3:
            examples.append(sorted((*anchors, *extra)))
    return {
        "with_repeats": total, "without_repeats": distinct, "examples": examples,
        "guaranteed_extra_ids": sorted(ident for ident, count in counts.items() if count == total),
        "top_extra_ids": counts.most_common(5), "possible_extras": len(counts),
    }


def historical_completions(teams, anchors):
    required = Counter(anchors)
    compatible = Counter()
    for team in teams:
        if required <= Counter(team):
            compatible[tuple(sorted(team))] += 1
    return {
        "sample": len(teams), "matches": compatible.total(), "distinct": len(compatible),
        "examples": [{"ids": team, "count": count} for team, count in compatible.most_common(3)],
    }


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

    @property
    def knockout_observed(self):
        return self.team is not None or any(options for options, _, _ in self.private.values())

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

    def dto(self, closed=False, historical_teams=()):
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
                     "outcome_space": self.space(anchors, keywords),
                     "historical_teams": self.history(historical_teams, anchors)}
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
            if len(matches) == 1:
                requirements = wave["options"][matches[0] - 1]["outcome_space"].get("alliance_model", {}).get("requirements", [])
                selection["model_fit"] = {
                    "outside_pool": sorted(set(team) - set(self.pool)),
                    "has_duplicates": len(held) != START_TEAM_SIZE,
                    "missing_alliances": [rule["id"] for rule in requirements if sum(
                        rule["id"] in self.heroes.get(ident, {}).get("keyword_ids", ()) for ident in held
                    ) < rule["minimum"]],
                }
        status = "closed" if closed or selection is not None else "reroll_pending" if pending else "offered" if waves else "waiting"
        for wave in waves:
            del wave["signature"]
        return {
            "match_id": self.match_id, "status": status, "waves": waves,
            "awaiting_reroll_offer": pending, "selection": selection,
        }

    def space(self, anchors, keywords):
        space = outcome_space(self.pool, anchors)
        if space["status"] != "hypothetical":
            return space
        requirements = [
            {"id": ident, "minimum": KNOWN_FIRST_TIER.get(ident, 1),
             "verified_threshold": ident in KNOWN_FIRST_TIER}
            for ident in sorted(set(keywords)) if ident in self.keywords
        ]
        filters = tuple((rule["minimum"], tuple(
            ident for ident in self.pool if rule["id"] in self.heroes[ident].get("keyword_ids", ())
        )) for rule in requirements)
        counts = modeled_completions(self.pool, anchors, filters)
        space["alliance_model"] = {
            **counts, "requirements": requirements,
            "guaranteed_heroes": [self.hero(ident) for ident in counts["guaranteed_extra_ids"]],
            "top_heroes": [{"hero": self.hero(ident), "count": count}
                           for ident, count in counts["top_extra_ids"]],
            "example_teams": [[self.hero(ident)["name"] for ident in team] for team in counts["examples"]],
        }
        return space

    def history(self, teams, anchors):
        history = historical_completions(teams, anchors)
        history["examples"] = [{"team": [self.hero(ident)["name"] for ident in example["ids"]],
                                "count": example["count"]} for example in history["examples"]]
        return history

    def hero(self, ident):
        hero = self.heroes.get(ident, {})
        return {"id": ident, "name": hero.get("name_de") or hero.get("name_en") or f"#{ident}",
                "tier": hero.get("gold_cost")}
