"""Command line: python3 -B -m oracle_config_check --manifest FILE --registry FILE [options]."""

import datetime
import json
from typing import Callable, Dict, List, Optional, TextIO

from . import model, rules

USAGE = "expected --manifest FILE --registry FILE [--today YYYY-MM-DD] [--max-age-factor N] [--min-grace N] [--pyth-max-age-ceiling N] [--json]"


def read_file(path: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read(model.MAX_BYTES + 1)
    except OSError:
        raise model.InputError("cannot read %s" % path)


def parse_args(argv: List[str]) -> Dict[str, str]:
    values: Dict[str, str] = {}
    flags = {"--manifest", "--registry", "--today", "--max-age-factor", "--min-grace", "--pyth-max-age-ceiling"}
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--json":
            values[arg] = "1"
        elif arg in flags and index + 1 < len(argv) and arg not in values:
            index += 1
            values[arg] = argv[index]
        else:
            raise model.InputError(USAGE)
        index += 1
    if "--manifest" not in values or "--registry" not in values:
        raise model.InputError(USAGE)
    return values


def build_options(values: Dict[str, str]) -> rules.Options:
    try:
        today = datetime.datetime.strptime(values["--today"], "%Y-%m-%d").date() if "--today" in values else datetime.date.today()
        factor = float(values.get("--max-age-factor", "2.0"))
        grace = int(values.get("--min-grace", "3600"))
        ceiling = int(values.get("--pyth-max-age-ceiling", "120"))
    except ValueError:
        raise model.InputError(USAGE)
    if factor <= 0 or factor != factor or grace < 0 or ceiling <= 0:
        raise model.InputError(USAGE)
    return rules.Options(today, factor, grace, ceiling)


def render(findings: List[rules.Finding], market_count: int, as_json: bool) -> str:
    counts = {sev: sum(1 for f in findings if f.severity == sev) for sev in rules.SEVERITIES}
    if as_json:
        return json.dumps({"findings": [f._asdict() for f in findings], "summary": dict(counts, markets=market_count)}, indent=2) + "\n"
    lines = ["%s %s: %s: %s" % (f.check, f.market, f.severity, f.message) for f in findings]
    lines.append("summary markets=%d errors=%d warnings=%d notes=%d" % (market_count, counts["error"], counts["warning"], counts["note"]))
    return "\n".join(lines) + "\n"


def main(argv: List[str], out: TextIO, err: TextIO, loader: Optional[Callable[[str], bytes]] = None) -> int:
    """Return the exit code. `loader` maps a path to bytes; tests pass in-memory files."""
    read = loader or read_file
    try:
        values = parse_args(argv)
        opts = build_options(values)
        registry = model.load_registry(values["--registry"], read(values["--registry"]))
        markets = model.load_markets(values["--manifest"], read(values["--manifest"]))
        rules.resolve(registry, markets)
    except model.InputError as exc:
        err.write("error: %s\n" % exc)
        return 2
    findings = rules.check_all(registry, markets, opts)
    out.write(render(findings, len(markets), "--json" in values))
    return 1 if any(f.severity == "error" for f in findings) else 0


def main_cli() -> int:
    import sys
    return main(sys.argv[1:], sys.stdout, sys.stderr)
