import copy
import io
import json
import os
import sys
import unittest
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True

from oracle_config_check import cli  # noqa: E402

SAMPLES = os.path.join(ROOT, "samples")
TODAY = ["--today", "2026-12-01"]


def feed(feed_id: str, chain: int, base: str, quote: str, **extra: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {"id": feed_id, "kind": "chainlink", "chain_id": chain, "base": base, "quote": quote, "decimals": 8, "heartbeat_s": 3600}
    item.update(extra)
    return item


REGISTRY: Dict[str, Any] = {
    "feeds": [
        feed("ETH-USD", 1, "ETH", "USD"),
        feed("CBX-ETH", 1, "CBX", "ETH", decimals=18, heartbeat_s=86400),
        feed("ALPHA-USD", 1, "ALPHA", "USD"),
        feed("PY-ALPHA-USD", 1, "ALPHA", "USD", kind="pyth", decimals=None, heartbeat_s=None, expo=-8),
        feed("ALPHA-USD-L2", 4242, "ALPHA", "USD"),
        feed("BETA-USD-L2B", 4343, "BETA", "USD"),
        feed("OLD-USD", 7001, "TOKA", "USD", decimals=6, deprecated_after="2026-12-15"),
        feed("SOON-USD", 7001, "TOKB", "USD", deprecated_after="2026-12-11"),
        feed("GONE-USD", 7001, "TOKC", "USD", deprecated_after="2026-11-30"),
    ],
    "l2_chain_ids": [4242, 4343],
    "l2_sequencer_feeds": {"4242": "SEQ-4242"},
}


def step(feed_id: str, decimals: Optional[int] = 8, age: Optional[int] = 3600, **extra: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {"feed": feed_id}
    if decimals is not None:
        item["declared_decimals"] = decimals
    if age is not None:
        item["max_age_s"] = age
    item.update(extra)
    return item


def market(name: str, unit: str, path: List[Dict[str, Any]], chain: int = 1, **extra: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {"market": name, "chain_id": chain, "unit": unit, "path": path}
    item.update(extra)
    return item


def run(markets: List[Dict[str, Any]], args: Optional[List[str]] = None, registry: Optional[Dict[str, Any]] = None) -> Tuple[int, str, str]:
    """Run the CLI in-process on in-memory JSON; nothing is read from or written to disk."""
    blobs = {"wiring.json": json.dumps({"markets": markets}).encode("utf-8"), "feeds.json": json.dumps(registry or REGISTRY).encode("utf-8")}
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(["--manifest", "wiring.json", "--registry", "feeds.json"] + TODAY + (args or []), out, err, loader=lambda path: blobs[path])
    return code, out.getvalue(), err.getvalue()


def lines(out: str) -> List[str]:
    return out.splitlines()


def findings(out: str) -> List[str]:
    return [line for line in lines(out) if not line.startswith("summary ")]


GOOD = market("CBX-USD", "USD", [step("CBX-ETH", 18, 90000), step("ETH-USD")])


class UnitPath(unittest.TestCase):
    def test_clean_two_market_manifest_exits_0(self) -> None:
        code, out, err = run([GOOD, market("ALPHA-USD", "USD", [step("ALPHA-USD")])])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines(out), ["summary markets=2 errors=0 warnings=0 notes=0"])

    def test_moonwell_shape_unit_break_fails(self) -> None:
        code, out, _ = run([market("CBX-USD", "USD", [step("CBX-ETH", 18, 90000)])])
        self.assertEqual(code, 1)
        self.assertEqual(findings(out), ["unit-path CBX-USD: error: path walks CBX/ETH; the path ends at ETH but the market unit is USD"])

    def test_correct_two_step_path_passes(self) -> None:
        code, out, _ = run([GOOD])
        self.assertEqual((code, findings(out)), (0, []))

    def test_inverted_step_fixes_a_path(self) -> None:
        path = [step("ALPHA-USD"), step("ETH-USD", invert=True)]
        self.assertEqual(run([market("ALPHA-ETH", "ETH", path)])[0], 0)
        code, out, _ = run([market("ALPHA-ETH", "ETH", [step("ALPHA-USD"), step("ETH-USD")])])
        self.assertEqual(code, 1)
        self.assertEqual(findings(out)[0], "unit-path ALPHA-ETH: error: path walks ALPHA/USD -> ETH/USD; step 2 starts at ETH but step 1 ends at USD; the path ends at USD but the market unit is ETH")

    def test_cross_chain_feed_fails(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [step("ALPHA-USD-L2")], sequencer={"feed": "SEQ-4242", "grace_s": 3600})])
        self.assertEqual(code, 1)
        self.assertEqual(findings(out), ["unit-path ALPHA-USD: error: step 1 feed ALPHA-USD-L2 is on chain 4242 but the market is on chain 1",
                                         "sequencer ALPHA-USD: note: chain 1 is not listed as an L2, so the sequencer block is not needed"])

    def test_unknown_feed_id_exits_2(self) -> None:
        self.assertEqual(run([market("X-USD", "USD", [step("NO-SUCH-FEED")])]), (2, "", "error: unknown feed ID NO-SUCH-FEED in market X-USD step 1\n"))


class MaxAge(unittest.TestCase):
    def test_missing_max_age_fails(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [step("ALPHA-USD", age=None)])])
        self.assertEqual(code, 1)
        self.assertEqual(findings(out), ["max-age ALPHA-USD: error: step 1 (ALPHA-USD) has no max_age_s, so a stale price is never refused"])

    def test_max_age_below_heartbeat_warns(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [step("ALPHA-USD", age=600)])])
        self.assertEqual(code, 0)
        self.assertTrue(findings(out)[0].startswith("max-age ALPHA-USD: warning: step 1 (ALPHA-USD) allows 600 s, below the 3600 s heartbeat; a healthy feed can be one heartbeat old"))

    def test_max_age_far_above_heartbeat_warns(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [step("ALPHA-USD", age=7201)])])
        self.assertEqual((code, findings(out)), (0, ["max-age ALPHA-USD: warning: step 1 (ALPHA-USD) allows 7201 s, more than 2 times the 3600 s heartbeat"]))
        self.assertEqual(findings(run([market("ALPHA-USD", "USD", [step("ALPHA-USD", age=7200)])])[1]), [])
        self.assertEqual(findings(run([market("ALPHA-USD", "USD", [step("ALPHA-USD", age=7201)])], ["--max-age-factor", "3"])[1]), [])

    def test_pyth_without_max_age_fails(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [{"feed": "PY-ALPHA-USD", "declared_expo": -8}])])
        self.assertEqual(code, 1)
        self.assertEqual(findings(out), ["max-age ALPHA-USD: error: step 1 (PY-ALPHA-USD) has no max_age_s, so a stale price is never refused"])

    def test_pyth_max_age_above_ceiling_warns(self) -> None:
        pyth = {"feed": "PY-ALPHA-USD", "declared_expo": -8, "max_age_s": 121}
        code, out, _ = run([market("ALPHA-USD", "USD", [pyth])])
        self.assertEqual((code, findings(out)), (0, ["max-age ALPHA-USD: warning: step 1 (PY-ALPHA-USD) allows 121 s, above the 120 s Pyth ceiling you chose (Pyth publishes no per-feed number)"]))
        self.assertEqual(findings(run([market("ALPHA-USD", "USD", [pyth])], ["--pyth-max-age-ceiling", "300"])[1]), [])


class Decimals(unittest.TestCase):
    def test_declared_8_vs_registry_18_decimals_fails_and_shows_10_pow_10(self) -> None:
        code, out, _ = run([market("CBX-USD", "USD", [step("CBX-ETH", 8, 90000), step("ETH-USD")])])
        self.assertEqual(code, 1)
        self.assertEqual(findings(out), ["decimals CBX-USD: error: step 1 (CBX-ETH) declares decimals 8 but the registry says 18; the scale factor is 10^10"])

    def test_pyth_expo_mismatch_fails_with_scale_factor(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [{"feed": "PY-ALPHA-USD", "declared_expo": -5, "max_age_s": 60}])])
        self.assertEqual((code, findings(out)), (1, ["decimals ALPHA-USD: error: step 1 (PY-ALPHA-USD) declares expo -5 but the registry says -8; the scale factor is 10^3"]))

    def test_feed_past_deprecated_after_fails_and_one_10_days_ahead_warns(self) -> None:
        code, out, _ = run([market("TOKB-USD", "USD", [step("SOON-USD", 8, 3600)], chain=7001)])
        self.assertEqual((code, findings(out)), (0, ["decimals TOKB-USD: warning: step 1 (SOON-USD) uses a feed deprecated after 2026-12-11, 10 days after 2026-12-01"]))
        code, out, _ = run([market("TOKC-USD", "USD", [step("GONE-USD", 8, 3600)], chain=7001)])
        self.assertEqual((code, findings(out)), (1, ["decimals TOKC-USD: error: step 1 (GONE-USD) uses a feed deprecated after 2026-11-30, which is on or before 2026-12-01"]))
        code, out, _ = run([market("TOKA-USD", "USD", [step("OLD-USD", 6, 3600)], chain=7001)])
        self.assertEqual((code, findings(out)), (0, ["decimals TOKA-USD: warning: step 1 (OLD-USD) uses a feed deprecated after 2026-12-15, 14 days after 2026-12-01"]))

    def test_answered_in_round_check_is_a_note(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [step("ALPHA-USD", answered_in_round_check=True)])])
        self.assertEqual(code, 0)
        self.assertEqual(len(findings(out)), 1)
        self.assertTrue(findings(out)[0].startswith("decimals ALPHA-USD: note: step 1 (ALPHA-USD): answered_in_round_check is deprecated in Chainlink's API reference"))


class Sequencer(unittest.TestCase):
    L2 = [step("ALPHA-USD-L2")]

    def test_l2_market_without_sequencer_block_fails(self) -> None:
        code, out, _ = run([market("ALPHA-L2", "USD", self.L2, chain=4242)])
        self.assertEqual((code, findings(out)), (1, ["sequencer ALPHA-L2: error: L2 chain 4242 needs a sequencer block using feed SEQ-4242"]))

    def test_grace_600_fails(self) -> None:
        code, out, _ = run([market("ALPHA-L2", "USD", self.L2, chain=4242, sequencer={"feed": "SEQ-4242", "grace_s": 600})])
        self.assertEqual((code, findings(out)), (1, ["sequencer ALPHA-L2: error: sequencer grace_s 600 is below the minimum 3600 (Chainlink's example waits 3600 s)"]))
        self.assertEqual(run([market("ALPHA-L2", "USD", self.L2, chain=4242, sequencer={"feed": "SEQ-4242", "grace_s": 600})], ["--min-grace", "600"])[0], 0)
        self.assertEqual(run([market("ALPHA-L2", "USD", self.L2, chain=4242, sequencer={"feed": "SEQ-4242", "grace_s": 3600})])[0], 0)

    def test_wrong_sequencer_feed_fails(self) -> None:
        code, out, _ = run([market("ALPHA-L2", "USD", self.L2, chain=4242, sequencer={"feed": "SEQ-9999", "grace_s": 3600})])
        self.assertEqual((code, findings(out)), (1, ["sequencer ALPHA-L2: error: sequencer feed SEQ-9999 is not the registry feed SEQ-4242 for chain 4242"]))

    def test_unlisted_l2_with_sequencer_fallback_passes(self) -> None:
        path = [step("BETA-USD-L2B")]
        code, out, _ = run([market("BETA-L2B", "USD", path, chain=4343, sequencer_fallback="pause borrowing by hand when the L2 halts")])
        self.assertEqual((code, findings(out)), (0, []))
        code, out, _ = run([market("BETA-L2B", "USD", path, chain=4343)])
        self.assertEqual(code, 1)
        self.assertTrue(findings(out)[0].startswith("sequencer BETA-L2B: error: L2 chain 4343 has no sequencer feed in the registry and the market sets no sequencer_fallback; Chainlink is 'no longer expanding"))

    def test_sequencer_block_on_non_l2_chain_is_a_note(self) -> None:
        code, out, _ = run([market("ALPHA-USD", "USD", [step("ALPHA-USD")], sequencer={"feed": "SEQ-4242", "grace_s": 3600})])
        self.assertEqual((code, findings(out)), (0, ["sequencer ALPHA-USD: note: chain 1 is not listed as an L2, so the sequencer block is not needed"]))


class Output(unittest.TestCase):
    def test_json_output_has_findings_and_summary(self) -> None:
        code, out, _ = run([market("CBX-USD", "USD", [step("CBX-ETH", 18, 90000)])], ["--json"])
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["summary"], {"error": 1, "warning": 0, "note": 0, "markets": 1})
        self.assertEqual(data["findings"][0]["check"], "unit-path")
        self.assertEqual(data["findings"][0]["market"], "CBX-USD")

    def test_bad_arguments_and_malformed_json_exit_2(self) -> None:
        usage = "error: expected --manifest FILE --registry FILE [--today YYYY-MM-DD] [--max-age-factor N] [--min-grace N] [--pyth-max-age-ceiling N] [--json]\n"
        for argv in ([], ["--manifest", "a.json"], ["--manifest", "a", "--registry", "b", "--bogus"], ["--manifest", "a", "--registry", "b", "--today", "12/01/2026"],
                     ["--manifest", "a", "--registry", "b", "--max-age-factor", "0"]):
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(cli.main(argv, out, err, loader=lambda path: b"{}"), 2)
            self.assertEqual((out.getvalue(), err.getvalue()), ("", usage))
        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["--manifest", "m.json", "--registry", "r.json"], out, err, loader=lambda path: b'{"markets": [' if path == "m.json" else json.dumps(REGISTRY).encode())
        self.assertEqual((code, out.getvalue(), err.getvalue()), (2, "", "error: m.json is not valid JSON\n"))
        broken = copy.deepcopy(REGISTRY)
        broken["feeds"][0]["heartbeat_s"] = 0
        self.assertEqual(run([GOOD], registry=broken)[::2], (2, "error: feeds.json feeds[0]: heartbeat_s must be a positive whole number\n"))

    def test_committed_samples_match_expected_exit_codes(self) -> None:
        def sample(name: str, *extra: str) -> Tuple[int, str, str]:
            out, err = io.StringIO(), io.StringIO()
            code = cli.main(["--manifest", os.path.join(SAMPLES, name), "--registry", os.path.join(SAMPLES, "registry.json")] + TODAY + list(extra), out, err)
            return code, out.getvalue(), err.getvalue()
        self.assertEqual(sample("clean.json"), (0, "summary markets=2 errors=0 warnings=0 notes=0\n", ""))
        code, out, _ = sample("broken.json")
        self.assertEqual((code, lines(out)[-1]), (1, "summary markets=4 errors=4 warnings=2 notes=1"))
        self.assertEqual(sample("malformed.json")[::2], (2, "error: %s is not valid JSON\n" % os.path.join(SAMPLES, "malformed.json")))


if __name__ == "__main__":
    unittest.main()
