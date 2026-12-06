"""Loading and validating the two JSON files. Everything works on in-memory bytes."""

import datetime
import json
from typing import Any, Dict, List, NamedTuple, Optional

MAX_BYTES = 1048576


class InputError(Exception):
    """An input file cannot be used (exit code 2)."""


class Feed(NamedTuple):
    id: str
    kind: str
    chain_id: int
    base: str
    quote: str
    decimals: Optional[int]
    expo: Optional[int]
    heartbeat_s: Optional[int]
    deprecated_after: Optional[datetime.date]


class Registry(NamedTuple):
    feeds: Dict[str, Feed]
    l2_chain_ids: List[int]
    sequencer_feeds: Dict[int, str]


class Step(NamedTuple):
    feed: str
    invert: bool
    max_age_s: Optional[int]
    declared_decimals: Optional[int]
    declared_expo: Optional[int]
    answered_in_round_check: bool


class Market(NamedTuple):
    name: str
    chain_id: int
    unit: str
    path: List[Step]
    sequencer: Optional[Dict[str, Any]]
    sequencer_fallback: Optional[str]
    answered_in_round_check: bool


def parse_json(name: str, data: bytes) -> Any:
    if len(data) > MAX_BYTES:
        raise InputError("%s is larger than %d bytes" % (name, MAX_BYTES))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("%s is not UTF-8" % name)
    try:
        return json.loads(text)
    except ValueError:
        raise InputError("%s is not valid JSON" % name)


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def need(obj: Dict[str, Any], key: str, kind: str, where: str) -> Any:
    """Return obj[key] when it has the wanted kind: 'str', 'int', 'pos' (positive int), 'list' or 'dict'."""
    value = obj.get(key)
    ok = {
        "str": isinstance(value, str) and value != "",
        "int": is_int(value),
        "pos": is_int(value) and value > 0,
        "list": isinstance(value, list),
        "dict": isinstance(value, dict),
    }[kind]
    if not ok:
        raise InputError("%s: %s must be %s" % (where, key, {"str": "a non-empty string", "int": "a whole number", "pos": "a positive whole number", "list": "a list", "dict": "an object"}[kind]))
    return value


def optional(obj: Dict[str, Any], key: str, kind: str, where: str) -> Any:
    return None if obj.get(key) is None else need(obj, key, kind, where)


def as_object(value: Any, where: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError("%s must be an object" % where)
    return value


def load_registry(name: str, data: bytes) -> Registry:
    top = as_object(parse_json(name, data), name)
    feeds: Dict[str, Feed] = {}
    for index, raw in enumerate(need(top, "feeds", "list", name)):
        where = "%s feeds[%d]" % (name, index)
        item = as_object(raw, where)
        feed_id = need(item, "id", "str", where)
        if feed_id in feeds:
            raise InputError("%s: feed id %s is listed twice" % (where, feed_id))
        kind = need(item, "kind", "str", where)
        if kind not in ("chainlink", "pyth"):
            raise InputError("%s: kind must be chainlink or pyth" % where)
        date = None
        raw_date = optional(item, "deprecated_after", "str", where)
        if raw_date is not None:
            try:
                date = datetime.datetime.strptime(raw_date, "%Y-%m-%d").date()
            except ValueError:
                raise InputError("%s: deprecated_after must be YYYY-MM-DD" % where)
        feeds[feed_id] = Feed(
            feed_id, kind, need(item, "chain_id", "int", where), need(item, "base", "str", where), need(item, "quote", "str", where),
            need(item, "decimals", "int", where) if kind == "chainlink" else None,
            need(item, "expo", "int", where) if kind == "pyth" else None,
            need(item, "heartbeat_s", "pos", where) if kind == "chainlink" else None,
            date)
    l2_ids = optional(top, "l2_chain_ids", "list", name) or []
    if not all(is_int(c) for c in l2_ids):
        raise InputError("%s: l2_chain_ids must hold whole numbers" % name)
    sequencers: Dict[int, str] = {}
    for key, value in (optional(top, "l2_sequencer_feeds", "dict", name) or {}).items():
        if not key.isdigit() or not isinstance(value, str) or not value:
            raise InputError("%s: l2_sequencer_feeds maps a chain id to a feed id string" % name)
        sequencers[int(key)] = value
    return Registry(feeds, list(l2_ids), sequencers)


def load_markets(name: str, data: bytes) -> List[Market]:
    top = as_object(parse_json(name, data), name)
    markets: List[Market] = []
    for index, raw in enumerate(need(top, "markets", "list", name)):
        where = "%s markets[%d]" % (name, index)
        item = as_object(raw, where)
        steps: List[Step] = []
        for number, raw_step in enumerate(need(item, "path", "list", where), 1):
            swhere = "%s step %d" % (where, number)
            step = as_object(raw_step, swhere)
            invert = step.get("invert", False)
            if not isinstance(invert, bool):
                raise InputError("%s: invert must be true or false" % swhere)
            steps.append(Step(need(step, "feed", "str", swhere), invert, optional(step, "max_age_s", "pos", swhere),
                              optional(step, "declared_decimals", "int", swhere), optional(step, "declared_expo", "int", swhere),
                              step.get("answered_in_round_check") is True))
        block = optional(item, "sequencer", "dict", where)
        if block is not None:
            need(block, "feed", "str", where + " sequencer")
            optional(block, "grace_s", "int", where + " sequencer")
        markets.append(Market(need(item, "market", "str", where), need(item, "chain_id", "int", where), need(item, "unit", "str", where),
                              steps, block, optional(item, "sequencer_fallback", "str", where), item.get("answered_in_round_check") is True))
    return markets
