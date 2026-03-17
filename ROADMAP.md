# Build Roadmap

## Guiding Principle

Build the minimum thing that proves each concept before moving to the next layer.
Do not build the hardware layer before the software layer works. Do not build the
UI before the data layer works. Follow the phases.

---

## Phase 1 — Software Only (no hardware required)

**Goal:** A working social feed application running on your laptop with two
Reticulum instances talking to each other over TCP localhost.

**Hardware needed:** None. Two terminal windows.

**Transport config:** Reticulum's AutoInterface automatically discovers other RNS
instances on the local network via UDP multicast. Run the app in two terminals
and they will find each other. No configuration needed.

### Phase 1 Deliverables (in order)

**1a. models.py**
All five SQLModel classes: Post, Reaction, Follow, Profile, Seen.
Database initialization function with WAL mode enabled.
Deduplication helper for posts.
No networking code yet — just the data layer.
Test: `python -c "from models import *; init_db(); print('DB OK')"` creates posts.db.

**1b. reticulum_layer.py**
Reticulum initialization and identity management.
LXMF router setup with propagation node enabled.
Incoming message callback that parses social payload and saves to SQLite.
Outgoing post function that formats payload and sends via LXMF.
Outgoing reaction function (tiny payload).
WebSocket notification hook (callback that main.py registers).
Test: Two terminals, each running the app, post from one, see it arrive in the other's DB.

**1c. main.py — routes only (no UI yet)**
FastAPI app setup.
Startup event: init_db() + start Reticulum layer.
WebSocket endpoint /ws for browser connections.
WebSocket manager (broadcast to all connected browsers on new post).
REST endpoints:
  - GET  /api/feed          — returns JSON list of posts from following graph
  - GET  /api/popular       — returns JSON list of popular posts (last 24h)
  - POST /api/post          — creates and sends a new post
  - POST /api/react         — sends a reaction to a post
  - POST /api/follow        — adds a follow
  - DELETE /api/follow/{key} — removes a follow
  - GET  /api/network       — returns list of visible nodes/peers
Test: `curl http://localhost:8080/api/feed` returns `[]`. Post via curl, verify in DB.

**1d. templates/base.html**
HTML5 boilerplate with Tailwind CDN and HTMX CDN loaded.
Navigation bar: Feed | Popular | Compose | Network
WebSocket connection: `hx-ext="ws" ws-connect="/ws"`
Dark-friendly color scheme (Tailwind slate palette).
PWA meta tags.

**1e. templates/feed.html**
Extends base.html.
List of post cards rendered from Jinja2 template variable.
Each card: display name (or truncated key), timestamp (relative), content, reaction counts.
HTMX WebSocket listener: when new post arrives via WS, prepend it to feed without reload.
Reply button opens compose in reply mode (hx-get to compose fragment).
Reaction buttons: hx-post to /api/react, updates count in place.

**1f. templates/compose.html**
Text area with live character counter (JavaScript: count on keyup).
Counter turns yellow at 300 chars, red at 350 (LoRa limit).
Submit via hx-post to /api/post.
Optional: reply_to field (pre-populated when replying).
After successful submit: clear form, flash confirmation.

**1g. templates/network.html**
List of known peers from /api/network.
Shows: node key (truncated), display name if known, last seen, transport type.
No auto-refresh needed — manual refresh link is fine.

**1h. static/manifest.json**
PWA manifest so Android users can "Add to Home Screen".
```json
{
  "name": "MeshSocial",
  "short_name": "MeshSocial",
  "start_url": "/",
  "display": "standalone",
  "background_color": "#0f172a",
  "theme_color": "#0f172a",
  "icons": [{"src": "/static/icon.png", "sizes": "192x192", "type": "image/png"}]
}
```

**Phase 1 complete when:**
- Two instances on same machine can exchange posts and reactions
- Feed updates in browser without page reload when new post arrives
- Character counter works and warns at LoRa limit
- Follow/unfollow works and filters the feed correctly

---

## Phase 2 — Physical LoRa Hardware

**Goal:** Same application, now working over real LoRa radio between two
Heltec V3/V4 boards flashed with RNode firmware.

**Hardware needed:**
- 2-3x Heltec WiFi LoRa 32 V3 or V4 (915 MHz for US)
- USB-A to USB-C data cables (not charge-only)
- Flash RNode firmware via: `pip install rnodeconf && rnodeconf --autoinstall`

**Changes to reticulum_layer.py:**
Add RNodeInterface configuration pointing to the serial port:
```python
# In ~/.reticulum/config, add:
# [[RNode LoRa Interface]]
#   type = RNodeInterface
#   interface_enabled = True
#   port = /dev/ttyUSB0
#   frequency = 915000000
#   bandwidth = 125000
#   txpower = 14
#   spreadingfactor = 9
#   codingrate = 5
```
No application code changes needed — Reticulum handles the rest.

**Test:** Walk to a different room or outside. Post from one node, verify receipt
on the other. Check transport_hint field shows "lora".

**Phase 2 complete when:**
- Posts traverse at least one LoRa hop successfully
- Reaction packets propagate correctly
- App behavior is identical to Phase 1 (same code, different transport)

---

## Phase 3 — Mobile Testing and Range

**Goal:** Test on Android via Termux. Validate range. Test multi-hop with
three nodes.

**Android setup:**
```bash
# In Termux:
pkg install python
pip install rns lxmf fastapi "uvicorn[standard]" sqlmodel jinja2 python-multipart
# Clone/copy app to Termux home
uvicorn main:app --host 0.0.0.0 --port 8080
# Open http://localhost:8080 in Android Chrome
# Optional: Add to Home Screen for PWA experience
```

**Three-node mesh test:**
- Node A (laptop, inside)
- Node B (Pi or phone, outside — acts as relay)
- Node C (laptop, around the corner — out of direct range of A)
Verify: Post from A arrives at C via B relay. This confirms mesh routing works.

**Phase 3 complete when:**
- App runs in Termux on Android without modification
- PWA install works on Android Chrome
- Multi-hop message delivery confirmed

---

## Phase 4 — Hardening and UX Polish

Defer everything in this phase until Phase 3 is working.

- Display name setup flow (first-run onboarding)
- Profile page (view your own node key, set display name and bio)
- Thread view (expand replies under a post)
- Mention system (@key or @displayname in post content)
- Local search (search your received posts by content)
- Post deletion (local only — broadcast a tombstone message)
- Mute/block (local filter, no network effect)
- Settings page (character limit override for non-LoRa, transport status)

---

## Phase 5 — Distribution (future, not now)

- Packaged installer for Raspberry Pi (shell script + systemd service)
- Android APK bundling Python runtime + app (Buildozer or similar)
- Hardware bundle concept: pre-flashed Heltec V3 + SD card with app
- Paid access model implementation (one-time purchase verification)

---

## What NOT to Build in Phase 1

- No image upload or display
- No audio
- No video
- No push notifications
- No email integration
- No public directory of nodes
- No centralized anything
- No analytics
- No rate limiting (add in Phase 4 if needed)
- No admin interface
- No multi-user (one identity per running instance)
