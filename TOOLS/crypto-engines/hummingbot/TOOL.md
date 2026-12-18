# Hummingbot

- **ID:** `hummingbot`
- **Category:** crypto-engines
- **Status:** `tested`
- **Publisher / maintainer:** Hummingbot Foundation and open-source contributors
- **Official website / documentation:** https://hummingbot.org/
- **Source repository:** https://github.com/hummingbot/hummingbot
- **License:** Apache-2.0
- **Reviewed source:** upstream release `v2.18.0`
- **Platforms:** Linux and macOS; Windows deployment should use a documented Docker/WSL path and be verified separately
- **Installation:** source/Conda workflow or Docker; upstream documents the `hbot` CLI and Docker Compose deployment
- **Last reviewed:** 2026-12-18

## What it provides

Hummingbot is a strategy and execution framework, not just an exchange SDK. Its current codebase includes:
- Python strategy scripts and reusable V2 controllers;
- order lifecycle executors for position, DCA, grid, arbitrage, TWAP and other patterns;
- centralized and decentralized exchange connectors;
- paper-trading connectors and CLI operations for bot lifecycle, status, logs and PnL;
- a web/API-oriented operating model and encrypted exchange-key storage.

The upstream README recommends a Conda-based source install for the `hbot` CLI or Docker Compose. The codebase is substantial; installation and operational complexity are higher than installing a single Python package.

## Exchange compatibility relevant to HOADF-Team

The upstream connector inventory reviewed on 2026-11-26 lists:
- **BingX:** Spot connector (`bing_x`) only.
- **Binance:** Spot and perpetual connectors.
- **Bybit:** Spot and perpetual connectors.

Do not infer BingX USDT-M perpetual support from the existence of the BingX spot connector. If BingX perpetuals are required as the primary market, Hummingbot does not currently satisfy the complete exchange/product matrix without a separately developed and maintained connector.

Connector presence is not a guarantee that every product, account mode, order type, region, or API endpoint works. Each exact connector and product must pass public-data and paper/demo tests before any live use.

## Installation and operational notes

- Follow the official installation documentation: https://hummingbot.org/installation/
- Prefer Docker or a disposable Linux VM for initial evaluation.
- Do not install on the user's machine as part of catalog discovery.
- The upstream README describes encrypted key storage; no API keys are required for source review or paper configuration.
- Keep live keys outside repositories and CI. Use least-privilege keys and disable withdrawals.
- The current README describes one bot per installation for the `hbot` CLI workflow; verify multi-instance orchestration requirements before planning production deployment.

## License and cost

- Apache License 2.0.
- Open-source software; exchange fees, VPS/cloud costs, and optional external services remain separate.
- Apache-2.0 is materially more permissive than GPL/AGPL for many commercial integration scenarios, subject to preserving notices and reviewing third-party dependencies.

## Verification

- **Source and license review:** completed against upstream README and LICENSE for release `v2.18.0`.
- **Docker installation/CLI:** passed with official image pinned by digest `sha256:3d1944b0e92c339099c4306ab405e63975248d7e63fb031ac2445e3b09cf2142`; `hbot --version` reported `2.18.0`, and CLI help succeeded.
- **Configuration and engine lifecycle:** passed with a disposable `simple_pmm` configuration; engine status reported `running=true` and strategy `simple_pmm`, then the container stopped cleanly.
- **Paper connector and simulated orders:** passed using the official `kraken_paper_trade` connector in GitHub Actions. The workflow requires a running `simple_pmm` strategy, zero runtime errors, positive paper balances, and status output containing the `kraken_paper_trade` connector, `BTC-USDT`, and at least one active simulated order (`buy` or `sell`). An earlier successful run also showed both sides; requiring both simultaneously proved timing-dependent and was removed after a later run correctly showed only an active `buy` order.
- **CI evidence:** PR #526 head `03a27d58bbed68659be583096d5cae5227cb8cf1`; workflows completed successfully: Trading engines smoke tests `50334269219`, Security tools smoke tests `50334269148`, Python quality `50334269335`.
- **Safety boundary:** no exchange credentials, real accounts, live orders, deposits, or withdrawals were used. This confirms only the Kraken paper-trading path in the pinned Linux CI environment; it does not verify live trading, other exchanges, Windows/macOS, or real VPS deployment.
- **Historical Binance result:** the earlier Binance paper connector attempt returned HTTP 451 from its public WebSocket endpoint. That result is retained as historical environment/eligibility evidence; Kraken paper connector verification now provides the successful supported paper path.
- **Status decision:** `tested` for installation and the Kraken paper runtime path. Live trading and other platform/connector combinations remain outside this verification.

## Sources

- Upstream README and current operating model: https://github.com/hummingbot/hummingbot/tree/v2.18.0
- Apache-2.0 license: https://github.com/hummingbot/hummingbot/blob/v2.18.0/LICENSE
- Connector inventory: https://github.com/hummingbot/hummingbot/tree/v2.18.0/hummingbot/connector
- Official installation: https://hummingbot.org/installation/
- Official Docker Compose runtime layout: https://github.com/hummingbot/hummingbot/blob/v2.18.0/docker-compose.yml
