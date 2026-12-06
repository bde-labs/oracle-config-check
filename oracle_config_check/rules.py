"""The four rule groups. Each returns findings for one market."""

import datetime
from typing import List, NamedTuple

from .model import Feed, InputError, Market, Registry, Step

CHECKS = ("unit-path", "max-age", "decimals", "sequencer")
SEVERITIES = ("error", "warning", "note")
HEARTBEAT_NOTE = "a healthy feed can be one heartbeat old (Chainlink: with values inside the deviation limits, a feed 'will only trigger an update every X minutes / hours')"
SEQUENCER_NOTE = "Chainlink is 'no longer expanding L2 Sequencer Uptime Feeds to additional networks'"
ANSWERED_NOTE = "answered_in_round_check is deprecated in Chainlink's API reference ('answeredInRound: Deprecated'), so the check adds nothing"


class Options(NamedTuple):
    today: datetime.date
    max_age_factor: float
    min_grace: int
    pyth_ceiling: int


class Finding(NamedTuple):
    check: str
    market: str
    severity: str
    message: str


def resolve(registry: Registry, markets: List[Market]) -> None:
    """Fail closed before any output: every step must name a feed in the registry."""
    for market in markets:
        for number, step in enumerate(market.path, 1):
            if step.feed not in registry.feeds:
                raise InputError("unknown feed ID %s in market %s step %d" % (step.feed, market.name, number))


def pair(feed: Feed, step: Step) -> str:
    return "%s/%s" % ((feed.quote, feed.base) if step.invert else (feed.base, feed.quote))


def unit_path(registry: Registry, market: Market) -> List[Finding]:
    out: List[Finding] = []
    if not market.path:
        return [Finding("unit-path", market.name, "error", "the path has no steps, so nothing prices this market in %s" % market.unit)]
    walked: List[str] = []
    reasons: List[str] = []
    ends = ""
    for number, step in enumerate(market.path, 1):
        feed = registry.feeds[step.feed]
        base, quote = (feed.quote, feed.base) if step.invert else (feed.base, feed.quote)
        walked.append(pair(feed, step) + (" (inverted)" if step.invert else ""))
        if number > 1 and base != ends:
            reasons.append("step %d starts at %s but step %d ends at %s" % (number, base, number - 1, ends))
        if feed.chain_id != market.chain_id:
            out.append(Finding("unit-path", market.name, "error", "step %d feed %s is on chain %d but the market is on chain %d" % (number, feed.id, feed.chain_id, market.chain_id)))
        ends = quote
    if ends != market.unit:
        reasons.append("the path ends at %s but the market unit is %s" % (ends, market.unit))
    if reasons:
        out.insert(0, Finding("unit-path", market.name, "error", "path walks %s; %s" % (" -> ".join(walked), "; ".join(reasons))))
    return out


def max_age(registry: Registry, market: Market, opts: Options) -> List[Finding]:
    out: List[Finding] = []
    for number, step in enumerate(market.path, 1):
        feed = registry.feeds[step.feed]
        if step.max_age_s is None:
            out.append(Finding("max-age", market.name, "error", "step %d (%s) has no max_age_s, so a stale price is never refused" % (number, feed.id)))
        elif feed.kind == "pyth":
            if step.max_age_s > opts.pyth_ceiling:
                out.append(Finding("max-age", market.name, "warning", "step %d (%s) allows %d s, above the %d s Pyth ceiling you chose (Pyth publishes no per-feed number)" % (number, feed.id, step.max_age_s, opts.pyth_ceiling)))
        else:
            beat = feed.heartbeat_s or 0
            if step.max_age_s < beat:
                out.append(Finding("max-age", market.name, "warning", "step %d (%s) allows %d s, below the %d s heartbeat; %s" % (number, feed.id, step.max_age_s, beat, HEARTBEAT_NOTE)))
            elif step.max_age_s > beat * opts.max_age_factor:
                out.append(Finding("max-age", market.name, "warning", "step %d (%s) allows %d s, more than %g times the %d s heartbeat" % (number, feed.id, step.max_age_s, opts.max_age_factor, beat)))
    return out


def decimals(registry: Registry, market: Market, opts: Options) -> List[Finding]:
    out: List[Finding] = []
    for number, step in enumerate(market.path, 1):
        feed = registry.feeds[step.feed]
        where = "step %d (%s)" % (number, feed.id)
        if feed.kind == "pyth":
            declared, actual, label = step.declared_expo, feed.expo, "expo"
        else:
            declared, actual, label = step.declared_decimals, feed.decimals, "decimals"
        if declared is None or actual is None:
            out.append(Finding("decimals", market.name, "error", "%s has no declared_%s to compare with the registry" % (where, label)))
        elif declared != actual:
            out.append(Finding("decimals", market.name, "error", "%s declares %s %d but the registry says %d; the scale factor is 10^%d" % (where, label, declared, actual, abs(declared - actual))))
        if feed.deprecated_after is not None:
            days = (feed.deprecated_after - opts.today).days
            if days <= 0:
                out.append(Finding("decimals", market.name, "error", "%s uses a feed deprecated after %s, which is on or before %s" % (where, feed.deprecated_after.isoformat(), opts.today.isoformat())))
            elif days <= 30:
                out.append(Finding("decimals", market.name, "warning", "%s uses a feed deprecated after %s, %d days after %s" % (where, feed.deprecated_after.isoformat(), days, opts.today.isoformat())))
        if step.answered_in_round_check:
            out.append(Finding("decimals", market.name, "note", "%s: %s" % (where, ANSWERED_NOTE)))
    if market.answered_in_round_check:
        out.append(Finding("decimals", market.name, "note", ANSWERED_NOTE))
    return out


def sequencer(registry: Registry, market: Market, opts: Options) -> List[Finding]:
    block = market.sequencer
    if market.chain_id not in registry.l2_chain_ids:
        if block is not None:
            return [Finding("sequencer", market.name, "note", "chain %d is not listed as an L2, so the sequencer block is not needed" % market.chain_id)]
        return []
    expected = registry.sequencer_feeds.get(market.chain_id)
    if expected is None:
        if market.sequencer_fallback:
            return []
        return [Finding("sequencer", market.name, "error", "L2 chain %d has no sequencer feed in the registry and the market sets no sequencer_fallback; %s" % (market.chain_id, SEQUENCER_NOTE))]
    if block is None:
        return [Finding("sequencer", market.name, "error", "L2 chain %d needs a sequencer block using feed %s" % (market.chain_id, expected))]
    out: List[Finding] = []
    if block["feed"] != expected:
        out.append(Finding("sequencer", market.name, "error", "sequencer feed %s is not the registry feed %s for chain %d" % (block["feed"], expected, market.chain_id)))
    grace = block.get("grace_s")
    if grace is None or grace < opts.min_grace:
        out.append(Finding("sequencer", market.name, "error", "sequencer grace_s %s is below the minimum %d (Chainlink's example waits 3600 s)" % ("is missing" if grace is None else grace, opts.min_grace)))
    return out


def check_all(registry: Registry, markets: List[Market], opts: Options) -> List[Finding]:
    out: List[Finding] = []
    for market in markets:
        out += unit_path(registry, market) + max_age(registry, market, opts) + decimals(registry, market, opts) + sequencer(registry, market, opts)
    return out
