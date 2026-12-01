# Product

<!-- impeccable:product-schema 1 -->

<!-- Record written 2026-12-01 from repository evidence (README.md, CHANGELOG.md, ops/bin/miniv-health-api.py, ops/ui/miniv-stack-home.html)
     and the maintainer's brief. Facts marked [inferred] await the maintainer's confirmation round; none are invented claims. -->

## Platform

web

## Users

Primary [inferred from README + brief]: the person who installed **MiniV Local Stack** on their own mini PC (reference host: AMD Ryzen AI Max 385 / Radeon 8050S, 64 GB UMA, Linux) and runs coding agents or long-context chat against the local router (`127.0.0.1:9161`). They are a homelab / local-LLM operator who already reads terminals, `btop`, `journalctl` and llama-server logs. Their job in the Command Center: **in a few seconds know whether the stack is alive and healthy** (router, models loaded, decode/prefill tok/s, systemd units, host RAM/VRAM/load) and, when something is wrong, **know what happened and what to do** (guards, bounded journal, runbooks).

Secondary [inferred]: the maintainer checking a remote host over the LAN during QA (read-only, control OFF).

## Product Purpose

MiniV Local Stack = local inference engine (llama.cpp fork + MiniV Router + Model Operator) installed in one command per OS. The **Command Center** is its operating window: a single-file SPA served by the local Health API (`:8788`, loopback by default, LAN opt-in via `MINIV_HEALTH_BIND`) that shows the **real** state of the stack and offers a few **fail-closed** actions. Success = the user never needs SSH to answer "is my stack OK, and if not, why?".

## Positioning

Same-host, stdlib-only, zero-CDN dashboard whose data is the machine itself (systemd `--user` units, bounded journal, llama-server `/slots` `/metrics` `/props`). Destructive actions (router restart, smoke, lanes) are **off by default**, token-gated, and refused (HTTP 409) when guards are tripped (maintenance lock, selector lease, busy slot; two consecutive idle checks).

## Operating Context

- Mini PC on a desk or rack, usually headless, often in a dim room; the page is opened from a laptop or phone on the LAN, or through an SSH tunnel.
- Sessions are short checks (seconds) or the page is left open on a second screen; refresh every 5–30 s (default 10 s).
- Traffic is bursty: the router is **idle most of the time**; tok/s only move when a request is in flight. Idle is the normal state, not an error.
- Spanish-first copy (default `es`), English toggle; persisted per browser.
- Offline-capable: no CDN, no external fonts or scripts; the only network calls go to the local API.

## Capabilities and Constraints

- Data contract (must be preserved): `GET /api/status` → `router{ok,url,health,props,models[{id,aliases,status,slots,derived{decode_tps,prefill_tps,spec_accept,requests_processing,tokens_predicted_total}}]}`, `presets[]`, `services[{unit,kind,active,nrestarts,since,probe}]`, `timers[]`, `failed[]` (stack units only), `other_failed[]`, `guards{maintenance_lock,selector_lease,slot_busy,router_restart_safe,reasons[]}`, `host{os,arch,kernel,cpus,mem_*,loadavg,uptime_s,disk,gpu,build}`, `api.control{enabled,token_provisioned}`, `status`, `generated`. `GET /api/journal?unit=&n=` (≤300 lines, stack units only). `GET /api/docs`, `GET /docs/<name>`. `POST /api/control|/api/smoke` with `X-Miniv-Token` (403 when control is OFF, 409 when guards trip).
- Technical constraints: one self-contained HTML file; vanilla JS (IIFE, strict); every dynamic value escaped (`esc()`); event delegation via `data-action`; no frameworks, no Tailwind, no CDN, no Google Fonts (system UI stack only); static gates in `ops/tests/test_stack_home_static.py`; `node --check` must pass.
- Navigation must actually navigate: one view visible at a time, state in the URL hash, keyboard accessible. (v0.2.1 shipped a nav that only changed the highlight — CSS specificity `.stack{display:grid}` overrode `section{display:none}`; all views stayed on one 4,288 px page.)
- Open decision: visual world (direction round pending). Open: whether the mobile layout is a tab bar or a stacked list (decide in build).

## Brand Commitments

- Product names: **MiniV Local Stack** (repo), **MiniV Stack Home** / **Command Center** (the SPA). Author: n30j0su3 (FreakingJSON). Spanish-first.
- Agency rules that bind this deliverable: no emojis or unicode glyphs as icons where a real icon is needed; no invented metrics (idle is shown as idle); no mention of internal models/agents in the UI; `#0a0a0a`-family dark base only if the chosen world calls for it; lateral padding ≥20 px on desktop; container ≤1400 px.

## Evidence on Hand

- Real `/api/status` and `/api/journal` payloads from the reference host (MiniV) and LAN QA screenshots ES/EN (private evidence repo, `miniv-command-center-20261201/`).
- v5 reference HTML (the maintainer's earlier static status page) — private path, not shipped; evidence of what the subject is, not visual authority.
- Absences that must not be fabricated: no user counts, no uptime percentages, no benchmarks beyond what `/metrics` reports live, no charts for data the API does not provide.

## Product Principles

1. **Status in three seconds.** The first viewport answers "is my stack OK?" without a click; everything else is one click away.
2. **Real data or an honest empty state.** Idle is idle; missing is missing; nothing is simulated.
3. **Fail-closed before the button.** Guards and their reasons are visible before any destructive action, and the action is disabled unless control was explicitly enabled.
4. **Operate, don't decorate.** The tool disappears into the task; expression lives in precise details, not ornaments.
5. **One file, zero external dependencies.** The page works on a LAN with no internet.

## Accessibility & Inclusion

- Body text contrast ≥4.5:1 on every surface; visible `:focus-visible` on every interactive element; `prefers-reduced-motion` honoured; ES/EN toggle reachable by keyboard.
