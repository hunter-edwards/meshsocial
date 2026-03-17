# MeshSocial — Claude Code Context

## What This Project Is

A decentralized social network built on the Reticulum network stack and LXMF messaging
protocol. It runs over LoRa radio, WiFi mesh, or the regular internet — the same
application works across all transports transparently.

Core values:
- No algorithm. Chronological feed from people you follow + a local popular tab.
- No ads. Ever.
- No bots. Identity is cryptographically bound to physical hardware (RNode/LoRa device).
- No central server. Every node is sovereign.
- Works without the internet. LoRa transport is fully off-grid.

## What This Project Is NOT

- Not a Meshtastic project (though Meshtastic hardware can be flashed with RNode firmware)
- Not a clone of NomadNet (NomadNet is a terminal BBS; this is a consumer social feed)
- Not trying to support video (LoRa physics prevent it; text + optional media hashes only)

## Reference Documents

Read these before writing any code:

- `docs/ARCHITECTURE.md` — full system architecture, layer diagram, design decisions
- `docs/STACK.md` — technology choices with rationale, do not deviate without reason
- `docs/SCHEMA.md` — SQLite database schema via SQLModel, all five tables
- `docs/ROADMAP.md` — phased build plan, what Phase 1 covers, what to defer

## Project Structure (target)

```
meshsocial/
├── CLAUDE.md               ← you are here
├── docs/                   ← reference documents
├── main.py                 ← FastAPI app entry point, routes, WebSocket
├── models.py               ← SQLModel classes (DB schema + Pydantic validation)
├── reticulum_layer.py      ← Reticulum/LXMF interface and event handling
├── feed.py                 ← Feed assembly, filtering, popular scoring
├── templates/
│   ├── base.html           ← Base layout, nav, WebSocket init
│   ├── feed.html           ← Main chronological feed view
│   ├── compose.html        ← Post composer with character counter
│   └── network.html        ← Node/mesh connection status
├── static/
│   ├── manifest.json       ← PWA manifest (Add to Home Screen on Android)
│   └── style.css           ← Minimal custom CSS (Tailwind handles most of it)
└── posts.db                ← SQLite database, auto-created on first run
```

## Critical Constraints

**Character limit:** ~350 UTF-8 characters per post over LoRa transport. LXMF overhead
is 111 bytes; Reticulum MTU over LoRa is 500 bytes (split-frame across two 255-byte
LoRa packets). Always display a live character counter in the composer.

**Identity:** Every user's identity IS their Reticulum keypair. No usernames, no
passwords, no accounts. Display name is stored locally and announced via LXMF. The
node's public key hash (truncated to ~12 chars) is the fallback display handle.

**No polling:** New posts arrive as LXMF events pushed to the FastAPI app. Use
WebSockets to push updates to the browser in real time. Never poll the network.

**Offline first:** The app must work with zero network connectivity. The local SQLite
database is the source of truth for the feed. Network connectivity is additive.

**Phase 1 is software only:** During initial development, use two Reticulum instances
connected via TCP localhost interface. No physical LoRa hardware required to start.
See `docs/ROADMAP.md`.

## Development Environment

- Python 3.11+
- Install: `pip install rns lxmf fastapi uvicorn sqlmodel jinja2 python-multipart`
- Run: `uvicorn main:app --reload --host 0.0.0.0 --port 8080`
- Access: `http://localhost:8080`

For TCP-only testing (no hardware), Reticulum auto-discovers local instances via
its AutoInterface. Two terminal sessions running the app will find each other on
the same machine or LAN with zero configuration.

## Key External Libraries

- `RNS` (rns) — Reticulum Network Stack Python library
- `LXMF` (lxmf) — Lightweight Extensible Message Format, messaging protocol on RNS
- `FastAPI` — async web framework, WebSocket support built in
- `SQLModel` — SQLAlchemy + Pydantic bridge, one class = DB table + API schema
- `Jinja2` — server-side HTML templates
- HTMX — loaded via CDN in base.html, no npm/build step
- Tailwind — loaded via CDN play script in base.html, no build step

## What Claude Code Should NOT Do

- Do not add React, Vue, or any JS framework
- Do not add a build pipeline (webpack, vite, etc.)
- Do not use LoRaWAN — this project uses raw LoRa via RNode firmware + Reticulum
- Do not implement custom cryptography — use what Reticulum/LXMF provides
- Do not add user authentication — Reticulum identity IS authentication
- Do not add a separate database server (PostgreSQL, MySQL, etc.) — SQLite only
- Do not implement the Meshtastic protocol — we use Reticulum/LXMF exclusively
