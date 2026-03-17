# Database Schema

SQLite database via SQLModel. Five tables. No foreign key constraints needed —
keep it simple, use application-level joins where required.

Database file: `./posts.db` (auto-created on first run via `SQLModel.metadata.create_all(engine)`)

## Tables

### posts

The core content store. Every post received from the network (including your own
outgoing posts) is saved here. LXMF delivers once — if it's not in this table,
it doesn't exist to your app.

```python
class Post(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)

    # LXMF message hash — globally unique identifier for this post
    # Derived by LXMF from SHA-256(destination + source + payload)
    # Use this to deduplicate incoming messages (same post can arrive
    # via multiple paths/propagation nodes)
    lxmf_hash: str = Field(index=True, unique=True)

    # Author's Reticulum address (hex string of 16-byte destination hash)
    author_key: str = Field(index=True)

    # Unix timestamp from LXMF message (set by sender, not receiver)
    timestamp: float = Field(index=True)

    # "post" | "reply" | "repost"
    post_type: str = Field(default="post")

    # lxmf_hash of the post being replied to (null for top-level posts)
    reply_to: Optional[str] = Field(default=None, index=True)

    # UTF-8 text content — max ~350 chars for LoRa single-packet delivery
    # Longer posts are valid but may not traverse LoRa links
    content: str

    # Bitmask:
    #   bit 0: has_media_hash (media_hash field is populated)
    #   bit 1: is_fragment (post was fragmented, may be incomplete)
    #   bit 2-4: fragment_index (0-7)
    #   bit 5: bridge_synced (arrived via internet bridge, not local mesh)
    flags: int = Field(default=0)

    # Optional IPFS-style CID or hash pointing to richer media content
    # Only fetchable by users with internet bridge access
    # LoRa users see content-only, bridge users see content + media
    media_hash: Optional[str] = Field(default=None)

    # When YOUR node received this post (local time, not sender time)
    # Used for local popular feed time window
    received_at: float = Field(default_factory=time.time)

    # Which transport delivered this (for diagnostics)
    # "lora" | "wifi" | "tcp" | "unknown"
    transport_hint: str = Field(default="unknown")
```

**Indexes:** `lxmf_hash` (unique, dedup), `author_key` (feed filtering),
`timestamp` (chronological sort), `reply_to` (thread lookup).

**Key query — following feed:**
```sql
SELECT * FROM post
WHERE author_key IN (SELECT following_key FROM follow)
ORDER BY timestamp DESC
LIMIT 50
```

**Key query — local popular (last 24h):**
```sql
SELECT post.*, COUNT(reaction.id) as reaction_count
FROM post
LEFT JOIN reaction ON reaction.post_id = post.lxmf_hash
WHERE post.received_at > (strftime('%s','now') - 86400)
GROUP BY post.id
ORDER BY reaction_count DESC
LIMIT 20
```

---

### reactions

One row per unique (post, sender, emoji) combination. If the same sender sends
the same emoji twice for the same post, deduplicate on insert (ignore duplicate).

```python
class Reaction(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)

    # lxmf_hash of the post being reacted to
    post_id: str = Field(index=True)

    # Reticulum address of the person reacting
    sender_key: str

    # Index into the supported emoji set (0-15 for MVP)
    # 0=❤️ 1=🔥 2=👍 3=😂 4=😮 5=😢 6=👎 7=🤝
    emoji_index: int

    # When this reaction arrived at your node
    received_at: float = Field(default_factory=time.time)

    class Config:
        # Enforce uniqueness at application level before insert
        pass  # Use: INSERT OR IGNORE in raw SQL, or check-before-insert
```

**Supported emoji set (MVP — 8 reactions, fits in 3 bits):**
```python
EMOJI_SET = ["❤️", "🔥", "👍", "😂", "😮", "😢", "👎", "🤝"]
```

**Reaction count query (for a single post):**
```sql
SELECT emoji_index, COUNT(*) as count
FROM reaction
WHERE post_id = ?
GROUP BY emoji_index
ORDER BY count DESC
```

---

### follows

Local following graph. This is purely local state — the network has no concept
of it. Used to filter the primary feed.

```python
class Follow(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)

    # Reticulum address of the node being followed
    following_key: str = Field(index=True, unique=True)

    # Display name at time of follow (may become stale — update from profiles)
    display_name: Optional[str] = None

    # When the follow was created
    added_at: float = Field(default_factory=time.time)
```

---

### profiles

Cached profile data for nodes seen on the network. Updated whenever an announce
or post arrives with profile metadata.

```python
class Profile(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)

    # Reticulum address — primary identifier
    node_key: str = Field(index=True, unique=True)

    # User-set display name (max 32 chars, announced periodically)
    display_name: Optional[str] = None

    # Short bio text (max 120 chars)
    bio: Optional[str] = None

    # Unix timestamp of last announce or message received from this node
    last_seen: float = Field(default_factory=time.time)

    # Which transport we last saw them on
    last_transport: str = Field(default="unknown")
```

**Upsert pattern (update on conflict):**
```python
existing = session.exec(
    select(Profile).where(Profile.node_key == key)
).first()
if existing:
    existing.display_name = name
    existing.last_seen = time.time()
    session.add(existing)
else:
    session.add(Profile(node_key=key, display_name=name))
session.commit()
```

---

### seen

Tracks which posts the local user has read. Used to show unread indicators.
Lightweight — just post hash and timestamp.

```python
class Seen(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)

    # lxmf_hash of the post that was seen
    post_id: str = Field(index=True, unique=True)

    # When the user viewed it
    seen_at: float = Field(default_factory=time.time)
```

---

## Initialization

In `main.py`, create all tables on startup:

```python
from sqlmodel import SQLModel, create_engine, Session, text

DATABASE_URL = "sqlite:///posts.db"
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
)

def init_db():
    SQLModel.metadata.create_all(engine)
    # Enable WAL mode for better concurrent read performance
    with engine.connect() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.execute(text("PRAGMA synchronous=NORMAL"))
        conn.commit()

# Call at startup:
# @app.on_event("startup")
# def on_startup():
#     init_db()
```

## Important: Deduplication

Posts can arrive multiple times via different propagation paths. Always check for
existing `lxmf_hash` before inserting a post. Use `INSERT OR IGNORE` or check
first:

```python
def save_post_if_new(session: Session, post: Post) -> bool:
    existing = session.exec(
        select(Post).where(Post.lxmf_hash == post.lxmf_hash)
    ).first()
    if existing:
        return False  # Already seen
    session.add(post)
    session.commit()
    return True  # New post, trigger WebSocket broadcast
```

Only broadcast to the browser UI when `save_post_if_new` returns `True`.
