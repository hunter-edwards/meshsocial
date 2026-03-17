# Stack Decisions

Every choice here was made deliberately. Do not substitute without understanding
the rationale.

## Backend: FastAPI

**Why:** Async-native Python framework. Built-in WebSocket support. Automatic
OpenAPI docs. Integrates cleanly with SQLModel. Reticulum's Python library is
async-compatible. Claude Code generates FastAPI extremely well.

**Do not substitute with:** Flask (no native async/WebSocket), Django (too heavy,
ORM conflicts with SQLModel), aiohttp (no batteries).

```bash
pip install fastapi uvicorn[standard]
```

Run: `uvicorn main:app --reload --host 0.0.0.0 --port 8080`

The `--host 0.0.0.0` is intentional — allows access from phone on same WiFi,
which is how mobile testing works before building a native app.

## ORM / Database: SQLModel

**Why:** Created by the FastAPI author. A single class definition produces both
the SQLAlchemy database table and the Pydantic validation model used in API
responses. This means no duplication between DB schema and API schema. Claude
Code generates SQLModel classes cleanly and predictably.

**Do not substitute with:** Raw SQLAlchemy (more verbose, no Pydantic bridge),
Tortoise ORM (async-only, less Claude Code familiarity), Peewee (no Pydantic).

```bash
pip install sqlmodel
```

Model pattern:
```python
from sqlmodel import SQLModel, Field
from typing import Optional
import time

class Post(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    lxmf_hash: str = Field(index=True, unique=True)
    author_key: str = Field(index=True)
    timestamp: float
    post_type: str = Field(default="post")  # post | reply | repost
    reply_to: Optional[str] = None
    content: str
    flags: int = Field(default=0)
    media_hash: Optional[str] = None
    received_at: float = Field(default_factory=time.time)
```

## Database: SQLite

**Why:** Zero configuration, no server process, single file, Python stdlib support,
more than sufficient for local single-user application. The entire social layer
state of an active user for a full year is well under 100MB.

**Do not substitute with:** PostgreSQL, MySQL, or any server-based database. This
application runs on a Raspberry Pi or laptop, not in a data center.

SQLite file location: `./posts.db` relative to app working directory.

Enable WAL mode on startup for better concurrent read performance:
```python
from sqlmodel import create_engine
engine = create_engine("sqlite:///posts.db", connect_args={"check_same_thread": False})
# Run after engine creation:
# with engine.connect() as conn:
#     conn.execute(text("PRAGMA journal_mode=WAL"))
```

## Frontend: HTMX + Jinja2

**Why HTMX instead of React/Vue:**
- No build pipeline (no npm, no webpack, no node_modules)
- No JavaScript framework to learn or maintain
- Templates render server-side — Claude Code generates HTML + Python together
  in one coherent flow rather than splitting context across two languages
- WebSocket support via `hx-ws` attribute — new posts appear in feed without
  any JavaScript written by the developer
- Works perfectly as a PWA
- A social feed with compose + two tabs does not need React's complexity

**Why Jinja2:** Ships with FastAPI, no additional install, Claude Code knows it
extremely well, syntax is clean and readable.

Load HTMX via CDN in base.html — no install:
```html
<script src="https://unpkg.com/htmx.org@2.0.4"></script>
<script src="https://unpkg.com/htmx-ext-ws@2.0.1/ws.js"></script>
```

**Do not add:** React, Vue, Svelte, Angular, or any component framework.

## CSS: Tailwind via CDN Play Script

**Why:** Claude Code generates Tailwind utility classes reliably and quickly.
No build step required with the CDN play version.

Load in base.html:
```html
<script src="https://cdn.tailwindcss.com"></script>
```

Note: The CDN play version is fine for development and small deployments. If
this ever needs production optimization, add the Tailwind CLI build step then.
Do not add it now.

## Network: Reticulum (RNS) + LXMF

```bash
pip install rns lxmf
```

**RNS** is the networking stack. It handles routing, encryption, transport
abstraction. Your app uses it indirectly through LXMF.

**LXMF** is the messaging protocol on top of RNS. Your app sends and receives
LXMF messages. Each message has a destination (16-byte address hash), source
(16-byte address hash), Ed25519 signature (64 bytes), timestamp, and payload.

Key LXMF concepts your code uses:

```python
import RNS
import LXMF

# Initialize Reticulum (auto-configures from ~/.reticulum/config)
reticulum = RNS.Reticulum()

# Create or load identity
identity = RNS.Identity()  # generates new keypair
# or: identity = RNS.Identity.from_file("identity_file")

# Create LXMF router
router = LXMF.LXMRouter(storagepath="~/.lxmf")

# Register a local delivery destination (your "inbox")
local_node = router.register_delivery_identity(identity)

# Set message received callback
router.register_delivery_callback(handle_incoming_message)

# Send a message
destination_hash = bytes.fromhex("a3f921...")
lxm = LXMF.LXMessage(
    RNS.Destination(None, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery"),
    local_node,
    "your payload bytes here",
    title="",
    desired_method=LXMF.LXMessage.PROPAGATED
)
router.handle_outbound(lxm)
```

The actual integration code lives in `reticulum_layer.py`. See ROADMAP.md for
what to build in Phase 1 vs later.

## Full Install Command

```bash
pip install rns lxmf fastapi "uvicorn[standard]" sqlmodel jinja2 python-multipart
```

That's the entire dependency list. No other packages are needed for Phase 1.

## Development Tooling

No special tooling required. Claude Code operates directly on the files.

Suggested `.gitignore`:
```
posts.db
__pycache__/
*.pyc
.env
~/.reticulum/
~/.lxmf/
```

Do not commit `posts.db` or Reticulum identity files. Each deployment generates
its own identity.
