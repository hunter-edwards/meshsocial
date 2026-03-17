# Architecture

## System Overview

MeshSocial is a five-layer system. Each layer has a single responsibility and a
clean interface to the layer above it. The social application only talks to the
Reticulum/LXMF layer — it does not know or care what physical transport is running
underneath.

```
┌─────────────────────────────────────────────────────┐
│  Layer 5 — Browser UI                               │
│  HTMX + Jinja2 templates + Tailwind                 │
│  Connects via HTTP + WebSocket to localhost:8080     │
└──────────────────────┬──────────────────────────────┘
                       │ HTTP / WebSocket
┌──────────────────────▼──────────────────────────────┐
│  Layer 4 — Social Application (YOUR CODE)           │
│  FastAPI + SQLModel + SQLite                        │
│  Feed assembly, post creation, reaction tracking    │
│  reticulum_layer.py bridges to Layer 3              │
└──────────────────────┬──────────────────────────────┘
                       │ Python RNS + LXMF API
┌──────────────────────▼──────────────────────────────┐
│  Layer 3 — Identity + Messaging                     │
│  Reticulum Network Stack (RNS) + LXMF               │
│  Keypair identity, Ed25519 signatures, routing      │
│  LXMF propagation nodes for store-and-forward       │
└──────────────────────┬──────────────────────────────┘
                       │ RNS interface abstraction
┌──────────────────────▼──────────────────────────────┐
│  Layer 2 — Transport Adapter                        │
│  Reticulum handles this automatically               │
│  Normalizes LoRa / WiFi / TCP into one interface    │
└──────────────────────┬──────────────────────────────┘
                       │ Physical medium
┌──────────────────────▼──────────────────────────────┐
│  Layer 1 — Physical Transport (pluggable)           │
│  LoRa via RNode (USB serial)                        │
│  WiFi via AutoInterface                             │
│  TCP/Internet via TCPClientInterface                │
└─────────────────────────────────────────────────────┘
```

## What Reticulum/LXMF Provides (free, do not reimplement)

- **Cryptographic identity:** Ed25519 keypair generated on first run, stored in
  `~/.reticulum/`. The public key hash IS the user's address. No registration needed.
- **Message signing:** Every LXMF message is signed with the sender's Ed25519 key.
  Recipients can verify authenticity. Spoofing is cryptographically impossible.
- **Encryption:** All traffic is encrypted by default. No plaintext on the wire.
- **Routing:** Reticulum auto-discovers paths to destinations across multiple hops.
  Your app calls `send(destination, payload)` — routing is invisible.
- **Store-and-forward:** LXMF Propagation Nodes cache messages for offline recipients.
  When a user comes back in range, queued messages are delivered automatically.
- **Transport abstraction:** LoRa, WiFi, and TCP look identical to the application
  layer. Reticulum handles the split-frame MTU negotiation for LoRa transparently.
- **Overhead:** LXMF message overhead is 111 bytes (destination hash 16B + source
  hash 16B + Ed25519 signature 64B + msgpack framing ~15B). This is already paid.

## What Your Application Provides

Everything above Layer 3 that makes this a social network rather than a messaging
system:

- **Social post format:** An LXMF message carrying a structured payload (post type,
  reply_to reference, text content, optional media hash, reaction data).
- **Feed semantics:** Following graph. Chronological assembly. Local popular tab.
- **Persistence:** SQLite database storing received posts, reactions, profiles, follows.
  LXMF delivers once — if you don't save it, it's gone.
- **Reaction aggregation:** Reaction packets arrive individually over time. The app
  accumulates them against posts and maintains running counts.
- **Web UI:** FastAPI serves the browser interface. HTMX handles real-time updates
  via WebSocket without JavaScript frameworks.

## Packet Budget

Reticulum MTU over LoRa: **500 bytes** (transparently split across two 255-byte
LoRa frames by RNode firmware — invisible to the application layer).

LXMF overhead: **111 bytes** (fixed, always present, includes identity + crypto).

Available for social payload: **~389 bytes**.

```
Social payload breakdown (~389 bytes):
  post_type    1 byte    (post / reply / reaction / repost)
  reply_to     4 bytes   (hash reference to parent post, 0x00000000 if none)
  flags        1 byte    (has_media_hash | is_fragment | fragment_index)
  media_hash  32 bytes   (optional IPFS-style CID for richer content on bridge)
  text        ~350 bytes (~320-350 UTF-8 characters, English ASCII)
```

~350 characters is the LoRa single-packet budget. Posts exceeding this on higher-
bandwidth transports (WiFi, internet) can be longer — the app should display a
warning at 350 chars indicating LoRa delivery will truncate.

## Reaction Packet

Reactions are separate tiny LXMF messages. Because LXMF already provides source
identity and signature, a reaction payload is literally 5 bytes:

```
  post_ref   4 bytes   (first 4 bytes of referenced post's LXMF hash)
  emoji      1 byte    (index into supported emoji set, max 255 types)
```

Total on-wire: 111 (LXMF overhead) + 5 (payload) = 116 bytes. Trivially propagated
across LoRa. Counts are eventually consistent — a LoRa user sees the count tick up
as reaction packets arrive over the next minutes.

## Identity Model

A user's identity is their Reticulum keypair. Specifically:

- **Address:** 16-byte truncated SHA-256 hash of their public key. Globally unique.
- **Display handle:** First 6 bytes of address rendered as hex (e.g. `a3f921`).
  Shown when no display name is known.
- **Display name:** User-set string (max 32 chars), announced via periodic LXMF
  announce packets. Stored locally in the `profiles` table when received.
- **Verification:** Every post is signed. The app verifies the signature matches
  the claimed source address before storing. Unsigned or invalid posts are dropped.

There are no accounts, passwords, email addresses, or phone numbers anywhere in
the system. Hardware ownership IS identity.

## Feed Assembly

Two feeds:

**Following feed (primary):**
```sql
SELECT * FROM posts
WHERE author_key IN (SELECT following_key FROM follows)
ORDER BY timestamp DESC
LIMIT 50
```

**Local popular (secondary tab):**
```sql
SELECT p.*, COUNT(r.id) as reaction_count
FROM posts p
LEFT JOIN reactions r ON r.post_id = p.id
WHERE p.received_at > (strftime('%s','now') - 86400)
GROUP BY p.id
ORDER BY reaction_count DESC
LIMIT 20
```

"Local" means posts that arrived via your mesh — not global trending. What's popular
in your physical area is different from what's popular on the internet.

## WebSocket Event Flow

```
LoRa radio receives packet
    → Reticulum decodes and routes
    → LXMF delivers to your app's message handler
    → reticulum_layer.py validates signature, parses payload
    → Saves to SQLite (posts or reactions table)
    → Fires WebSocket broadcast to all connected browsers
    → HTMX hx-ws receives event
    → New post prepended to feed div without page reload
```

## Storage Layout

```
~/.reticulum/           Managed by RNS — keys, routing tables, interface config
~/.lxmf/                Managed by LXMF — propagation store, delivery state
~/meshsocial/posts.db   Managed by your app — feed, follows, reactions, profiles
```

Three directories, no overlap, no conflicts. Your app only writes to `posts.db`.

## Transport Modes and Capability Tiers

| Transport       | Char limit | Images | Audio | Video |
|-----------------|------------|--------|-------|-------|
| LoRa (RNode)    | ~350       | No     | No    | No    |
| WiFi mesh       | ~2000+     | Yes*   | Yes*  | Short |
| Internet bridge | Unlimited  | Yes    | Yes   | Yes   |

*Via media_hash + bridge node fetch, not inline.

Design principle: **design for LoRa, enhance for everything else.** If a feature
requires more than 389 bytes, it must be optional and gracefully absent on LoRa.

## Propagation Node Role

Any node running your application can optionally act as an LXMF Propagation Node.
This means it caches posts for users who are temporarily out of range and delivers
them when they reconnect. Enabling this is a single LXMF configuration flag.

Nodes with internet access can act as bridge nodes — they sync local mesh posts to
the internet-accessible tier and vice versa. This is not required for the network
to function; it's an enhancement that enriches content for mesh-only users.
