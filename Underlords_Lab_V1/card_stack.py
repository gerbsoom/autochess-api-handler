"""Own shop observations and conditional post-match pool estimates."""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime


SHOP_SIZE = 5
POOL_CAPACITY = {1: 30, 2: 20, 3: 18, 4: 12, 5: 10}
KNOCKOUT_COPIES = {1: 1, 2: 2, 3: 4}
STANDARD_COPIES = {1: 1, 2: 3, 3: 9}
POOL_MAX_AGE_SECONDS = 15


@dataclass(frozen=True)
class ShopCard:
    unit_id: int
    gold_cost: int | None
    combine_two: bool | None
    combine_three: bool | None

    def merge(self, ranks, allow_model):
        if self.combine_three:
            return {"rank": 3, "source": "gsi"}
        if self.combine_two:
            return {"rank": 2, "source": "gsi"}
        if not allow_model or self.combine_two is not None or self.combine_three is not None:
            return None
        if ranks[1] == 1 and ranks[2] <= 1:
            return {"rank": 3 if ranks[2] == 1 else 2, "source": "knockout_model"}
        return None


@dataclass(frozen=True)
class ShopObservation:
    sequence: int
    received_at: str | None
    generation: int | None
    locked: bool | None
    reroll_cost: int | None
    slots: tuple[ShopCard | None, ...] | None

    @classmethod
    def from_private(cls, state, received_at):
        generation = state.get("shop_generation_id")
        if type(generation) is not int or generation < 0:
            generation = None
        units = state.get("shop_units")
        slots = None
        if isinstance(units, list) and len(units) == SHOP_SIZE and all(
            isinstance(unit, dict) and type(unit.get("unit_id")) is int and unit["unit_id"] >= -1
            for unit in units
        ):
            slots = tuple(
                ShopCard(unit["unit_id"], unit.get("gold_cost"),
                         optional_flag(unit.get("will_combine_two_stars")),
                         optional_flag(unit.get("will_combine_three_stars")))
                if unit["unit_id"] > 0 else None for unit in units
            )
        return cls(state["sequence_number"], received_at, generation, state.get("shop_locked"),
                   state.get("reroll_cost"), slots)


def optional_flag(value):
    return value if isinstance(value, bool) else None


@dataclass(frozen=True)
class PurchaseBoard:
    gold: int
    ranks: Counter


@dataclass(frozen=True)
class InferredPurchase:
    sequence: int
    generation: int
    slot: int
    unit_id: int
    gold_cost: int
    merged_to_rank: int | None


def infer_purchases(before, after, before_board, after_board):
    if before.generation != after.generation:
        return []
    removed = []
    for slot, (old, new) in enumerate(zip(before.slots, after.slots), 1):
        if old is not None and new is None:
            if type(old.gold_cost) is not int or old.gold_cost <= 0:
                return []
            removed.append((slot, old))
        elif (old.unit_id if old else None) != (new.unit_id if new else None):
            return []
    if not removed or before_board.gold - after_board.gold != sum(card.gold_cost for _, card in removed):
        return []

    before_ranks, after_ranks = before_board.ranks, after_board.ranks
    expected = before_ranks + Counter((card.unit_id, 1) for _, card in removed)
    target_rank = None
    if after_ranks != expected:
        if len(removed) != 1:
            return []
        card = removed[0][1]
        target_rank = 3 if card.combine_three else 2 if card.combine_two else None
        if target_rank is None or after_ranks - before_ranks != Counter({(card.unit_id, target_rank): 1}):
            return []
        consumed = before_ranks - after_ranks
        if any(ident != card.unit_id or rank >= target_rank for ident, rank in consumed):
            return []
        if not any(sum(copies[rank] * count for (_, rank), count in consumed.items()) + 1 == copies[target_rank]
                   for copies in (KNOCKOUT_COPIES, STANDARD_COPIES)):
            return []
    return [InferredPurchase(after.sequence, after.generation, slot, card.unit_id, card.gold_cost, target_rank)
            for slot, card in removed]


@dataclass(frozen=True)
class StackEntry:
    unit_id: int
    name: str
    tier: int | None
    shop_appearances: int
    inferred_purchases: int
    last_seen_generation: int | None
    observed_generations_since_seen: int | None
    own_units: int | None
    own_top_rank: int | None
    own_ranks: dict[int, int] | None
    own_nominal_copies: int | None
    own_shop_slots: int | None
    pool_capacity: int | None
    scenario_held: int | None
    scenario_held_own: int | None
    scenario_held_other: int | None
    scenario_other_holders: int | None
    scenario_remaining: int | None
    paid_copies_lower_bound: int | None
    pool_copies_upper_bound: int | None
    pool_status: str


@dataclass(frozen=True)
class CardStackDTO:
    match_id: str | None
    shop: ShopObservation | None
    shop_status: str
    observed_generations: int
    unobserved_generation_ids: int
    conflicting_slots: int
    holdings_sequence: int | None
    holdings_in_sync: bool
    pool_coverage: dict | None
    purchase_events: list[InferredPurchase]
    entries: list[StackEntry]


class CardStackStore:
    def __init__(self, heroes, match_id=None):
        self.heroes = heroes
        self.match_id = match_id
        self.shop = None
        self.slots_seen = {}
        self.appearances = Counter()
        self.unit_generations = defaultdict(Counter)
        self.generations = Counter()
        self.conflicts = 0
        self.purchase_shops = {}
        self.purchase_boards = {}
        self.purchases = {}

    def observe(self, state, received_at):
        observation = ShopObservation.from_private(state, received_at)
        if self.shop is None or observation.sequence > self.shop.sequence:
            self.shop = observation
        generation = observation.generation
        if observation.slots is None or generation is None:
            return
        for index, card in enumerate(observation.slots):
            if card is None:
                continue
            key = (generation, index)
            if key not in self.slots_seen:
                self.slots_seen[key] = card.unit_id
                self.appearances[card.unit_id] += 1
                self.generations[generation] += 1
                self.unit_generations[card.unit_id][generation] += 1
            else:
                previous = self.slots_seen[key]
                if previous is not None and previous != card.unit_id:
                    self.slots_seen[key] = None
                    self.appearances[previous] -= 1
                    self.generations[generation] -= 1
                    self.unit_generations[previous][generation] -= 1
                    self.conflicts += 1
        self.purchase_shops.setdefault(observation.sequence, observation)
        self.check_purchases(observation.sequence)

    def observe_public(self, state):
        gold = state.get("gold")
        units = state.get("units")
        if type(gold) is not int or gold < 0 or not isinstance(units, list):
            return
        ranks = Counter()
        for unit in units:
            if not is_hero_instance(unit, self.heroes):
                continue
            rank = unit.get("rank")
            if type(rank) is not int or rank not in KNOCKOUT_COPIES:
                return
            ranks[unit["unit_id"], rank] += 1
        sequence = state["sequence_number"]
        self.purchase_boards.setdefault(sequence, PurchaseBoard(gold, ranks))
        self.check_purchases(sequence)

    def check_purchases(self, sequence):
        for end in (sequence, sequence + 1):
            start = end - 1
            if start not in self.purchase_shops or end not in self.purchase_shops:
                continue
            if start not in self.purchase_boards or end not in self.purchase_boards:
                continue
            events = infer_purchases(self.purchase_shops[start], self.purchase_shops[end],
                                     self.purchase_boards[start], self.purchase_boards[end])
            for event in events:
                key = (event.generation, event.slot - 1)
                previous = self.purchases.get(key)
                if previous is None or event.sequence < previous.sequence:
                    self.purchases[key] = event

    def dto(self, public=None, pool=None, *, unavailable=False, knockout=False):
        shop = None if unavailable else self.shop
        shown = shop is not None and shop.slots is not None
        shop_counts = Counter(card.unit_id for card in shop.slots if card) if shown else Counter()
        holdings_known = public is not None and isinstance(public.get("units"), list)
        owned = Counter()
        top_ranks = {}
        own_ranks = defaultdict(Counter)
        own_paid = Counter()
        holdings_sequence = public.get("sequence_number") if holdings_known else None
        holdings_in_sync = bool(shown and holdings_sequence == shop.sequence)
        can_bound_own = holdings_in_sync and public.get("health") != 0 and not public.get("final_place")
        if holdings_known:
            for unit in public["units"]:
                if not is_hero_instance(unit, self.heroes):
                    continue
                ident = unit["unit_id"]
                owned[ident] += 1
                rank = unit.get("rank")
                if type(rank) is int and rank in KNOCKOUT_COPIES:
                    top_ranks[ident] = max(top_ranks.get(ident, 0), rank)
                    own_ranks[ident][rank] += 1
                if can_bound_own:
                    own_paid[ident] += paid_copy_floor(unit, self.heroes[ident])
        observed = sorted(gen for gen, count in self.generations.items() if count > 0)
        gaps = observed[-1] - observed[0] + 1 - len(observed) if observed else 0
        purchase_events = sorted(
            (event for key, event in self.purchases.items() if self.slots_seen.get(key) == event.unit_id),
            key=lambda event: (event.sequence, event.slot),
        )
        purchase_counts = Counter(event.unit_id for event in purchase_events)
        entries = []
        for ident in sorted(self.heroes.keys() | self.appearances.keys() | shop_counts.keys()):
            hero = self.heroes.get(ident, {})
            tier = hero.get("draft_tier")
            capacity = POOL_CAPACITY.get(tier)
            last_seen = max((gen for gen, count in self.unit_generations.get(ident, {}).items() if count > 0), default=None)
            since_seen = len(observed) - bisect_right(observed, last_seen) if last_seen is not None else None
            held, remaining, status = None, None, "unknown"
            if pool is not None and capacity is not None:
                held = pool.held[ident]
                if pool.complete:
                    remaining = capacity - held
                    status = "estimate"
                    if remaining < 0 or (remaining == 0 and shop_counts[ident]):
                        status, remaining = "conflict", None
                    elif remaining == 0:
                        status = "model_exhausted"
                else:
                    status = "partial"
            paid = pool.paid_at_sequence[ident] if pool is not None else own_paid[ident]
            ranks = own_ranks.get(ident, {})
            nominal = sum(KNOCKOUT_COPIES[rank] * count for rank, count in ranks.items()) if knockout and holdings_known else None
            upper_bound = None
            if paid > 0 and capacity is not None:
                upper_bound = capacity - paid
                if upper_bound < 0 or (upper_bound == 0 and shop_counts[ident]):
                    upper_bound, status = None, "conflict"
            entries.append(StackEntry(
                ident, hero.get("name_de") or hero.get("name_en") or f"#{ident}", tier,
                self.appearances[ident], purchase_counts[ident], last_seen, since_seen, owned[ident] if holdings_known else None,
                top_ranks.get(ident), dict(ranks) if holdings_known else None, nominal,
                shop_counts[ident] if shown else None, capacity, held,
                pool.own_held[ident] if held is not None else None,
                pool.other_held[ident] if held is not None else None,
                pool.other_holders[ident] if held is not None else None,
                remaining,
                paid if paid > 0 else None, upper_bound, status
            ))
        result = asdict(CardStackDTO(
            self.match_id, shop, "observed" if shown else "unavailable",
            len(observed), gaps, self.conflicts, holdings_sequence,
            holdings_in_sync,
            pool.coverage if pool is not None else None, purchase_events, entries
        ))
        if shown:
            for card, dto in zip(shop.slots, result["shop"]["slots"]):
                if card is not None:
                    ranks = own_ranks.get(card.unit_id, Counter())
                    dto["merge"] = card.merge(ranks, knockout and holdings_in_sync)
        return result


def is_hero_instance(unit, heroes):
    position = unit.get("position") or {}
    return (unit.get("unit_id") in heroes and unit.get("unit_cap_cost") == 1
            and not unit.get("is_placeable_item") and type(position.get("y")) is int
            and position["y"] >= -1)


def paid_copy_floor(unit, hero):
    """Conditional minimum if resale gold never exceeds the amount paid."""
    price = hero.get("gold_cost")
    value = unit.get("gold_value")
    rank = unit.get("rank")
    if (type(price) is not int or price <= 0 or type(value) is not int or value <= 0
            or type(rank) is not int or value > price * STANDARD_COPIES.get(rank, 0)):
        return 0
    return (value + price - 1) // price


def seconds_between(later, earlier):
    if later is None or earlier is None:
        return None
    try:
        return (datetime.fromisoformat(later.replace("Z", "+00:00"))
                - datetime.fromisoformat(earlier.replace("Z", "+00:00"))).total_seconds()
    except (TypeError, ValueError):
        return None


class ReplayPool:
    """Conditional Knockout scenario from recent public boards; excludes private shops."""
    def __init__(self, heroes, roster_size, states, sequence, received_at, own_slot=None):
        self.held = Counter()
        self.own_held = Counter()
        self.other_held = Counter()
        self.other_holders = Counter()
        self.paid_at_sequence = Counter()
        self.coverage = {"expected": roster_size, "recent_active": 0, "eliminated": 0,
                         "missing_or_stale": roster_size, "oldest_active_age_seconds": None,
                         "active_at_sequence": 0}
        ages = []
        for state, at in states:
            if (state.get("final_place") or 0) > 0 or state.get("health") == 0:
                self.coverage["eliminated"] += 1
                continue
            age = seconds_between(received_at, at)
            synchronized = state["sequence_number"] == sequence
            if synchronized:
                age = 0
            if age is None or not 0 <= age <= POOL_MAX_AGE_SECONDS or not isinstance(state.get("units"), list):
                continue
            ages.append(age)
            self.coverage["active_at_sequence"] += synchronized
            observed = Counter()
            for unit in state["units"]:
                if is_hero_instance(unit, heroes):
                    ident = unit["unit_id"]
                    observed[ident] += KNOCKOUT_COPIES.get(unit.get("rank"), 0)
                    if synchronized:
                        self.paid_at_sequence[ident] += paid_copy_floor(unit, heroes[ident])
            self.held.update(observed)
            if state.get("player_slot") == own_slot:
                self.own_held.update(observed)
            else:
                self.other_held.update(observed)
                self.other_holders.update(ident for ident, count in observed.items() if count > 0)
        self.coverage["recent_active"] = len(ages)
        self.coverage["missing_or_stale"] -= len(ages) + self.coverage["eliminated"]
        self.coverage["oldest_active_age_seconds"] = max(ages, default=None)
        self.complete = roster_size > 0 and self.coverage["missing_or_stale"] == 0
