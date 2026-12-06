# oracle-config-check

Check offline oracle configuration files for common wiring errors.

[![Checks](https://github.com/bde-labs/oracle-config-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/oracle-config-check/actions/workflows/checks.yml) ![Python](https://img.shields.io/badge/python-3.9%2B-blue) ![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen) ![License](https://img.shields.io/badge/license-MIT-blue)

## Quickstart

From a checkout containing the included samples:

```sh
uvx --from git+https://github.com/bde-labs/oracle-config-check oracle-config-check --manifest samples/clean.json --registry samples/registry.json --today 2026-12-01
pipx install git+https://github.com/bde-labs/oracle-config-check
oracle-config-check --manifest samples/clean.json --registry samples/registry.json --today 2026-12-01
python3 -B -m oracle_config_check --manifest samples/clean.json --registry samples/registry.json --today 2026-12-01
```

Example output:

```text
summary markets=2 errors=0 warnings=0 notes=0
```


An offline lint for a made-up DeFi "oracle wiring" file: which price feed each market reads, on which chain, how old a price may get, and how many decimals the feed has. It compares that file with a made-up registry of feed facts. It reads two JSON files and nothing else: no RPC, no web requests, no keys. It gives no trading or investment advice and names no token as a recommendation.

This is a configuration lint, not an audit. It cannot see on-chain state, contract code or market liquidity, and it cannot tell whether a registry entry matches a real feed.

## Run

```
python3 -B -m oracle_config_check --manifest wiring.json --registry feeds.json [--today YYYY-MM-DD] [--max-age-factor 2.0] [--min-grace 3600] [--pyth-max-age-ceiling 120] [--json]
```

Python 3.9 or newer, standard library only. Exit 0 when there is no `error`, 1 when there is one, 2 for a bad argument, malformed JSON or an unknown feed ID (one `error:` line on stderr, nothing on stdout). `--today` defaults to the system date; the samples pass it so the output never changes.

## Checks

| Check id | What it reports |
|---|---|
| `unit-path` | A path whose steps do not chain (each step's quote must be the next step's base, swapping when `invert` is true), does not end in the market's `unit`, or uses a feed from another chain. |
| `max-age` | A missing `max_age_s` (error). For Chainlink-style feeds, a value below the heartbeat or above heartbeat times `--max-age-factor` (warning). For Pyth feeds, a value above `--pyth-max-age-ceiling` (warning). |
| `decimals` | A declared decimals or expo that differs from the registry (error, with the 10^n scale factor), a feed past `deprecated_after` (error) or within 30 days of it (warning), and a note for `answered_in_round_check`. |
| `sequencer` | An L2 market without a sequencer block that names the registry's feed and a `grace_s` of at least `--min-grace` (error). An L2 with no registry sequencer feed needs a `sequencer_fallback`. A sequencer block on a non-L2 chain is a note. |

Each line reads `<check-id> <market>: <severity>: <message>`, followed by a `summary` line.

## Limits

- Pyth publishes no recommended maximum age per feed, so the ceiling is your own choice.
- Chainlink says it is "no longer expanding L2 Sequencer Uptime Feeds to additional networks", and its example waits 3600 s after the sequencer returns. The default `--min-grace` copies that example.
- Chainlink's `answeredInRound` field is marked "Deprecated" in its API reference.
- The registry and every sample here are invented: made-up tickers, made-up chain IDs, no real addresses and no vendor metadata.
- Paired snapshot settings (such as a rate and its timestamp moving together), thin-market manipulation, confidence-interval policy, Solana accounts and fixing files are out of scope.

## Contributing

Report problems in [issues](https://github.com/bde-labs/oracle-config-check/issues) or discuss ideas in [discussions](https://github.com/bde-labs/oracle-config-check/discussions).
