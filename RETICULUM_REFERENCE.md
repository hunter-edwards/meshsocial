# Reticulum + LXMF Reference

Working code patterns for the Reticulum Network Stack and LXMF protocol.
This file exists so Claude Code has concrete API examples rather than guessing.

## Core Concepts

**Reticulum (RNS):** The networking layer. Handles routing, encryption, transport
abstraction. Initialized once per process. Reads config from `~/.reticulum/config`.

**Identity:** An Ed25519 keypair. Created once and persisted to disk. The 16-byte
truncated SHA-256 hash of the public key is the node's network address.

**LXMF:** The messaging protocol on top of RNS. Handles message formatting,
signing, delivery, and store-and-forward via propagation nodes. Your social posts
are LXMF messages with structured payloads.

**Destination:** A named, addressable endpoint. In LXMF, your delivery inbox is
a Destination that the LXMRouter manages. Others send messages to your destination.

## Minimal Working Setup

```python
import RNS
import LXMF
import time

# Initialize Reticulum — reads ~/.reticulum/config automatically
# First run creates default config with AutoInterface (discovers local peers)
reticulum = RNS.Reticulum()

# Load or create identity
IDENTITY_FILE = "~/.meshsocial_identity"
if RNS.Identity.from_file(IDENTITY_FILE):
    identity = RNS.Identity.from_file(IDENTITY_FILE)
else:
    identity = RNS.Identity()
    identity.to_file(IDENTITY_FILE)

# Your node's address (hex string, 32 chars = 16 bytes)
my_address = RNS.prettyhex(identity.hash)
print(f"My address: {my_address}")

# Create LXMF router with local storage for propagation cache
router = LXMF.LXMRouter(
    storagepath=os.path.expanduser("~/.lxmf"),
    autopeer=True  # Automatically peer with propagation nodes in range
)

# Register your delivery identity (creates your inbox destination)
local_node = router.register_delivery_identity(
    identity,
    display_name="MyNode",  # Announced to network
    stamp_cost=0            # No proof-of-work required to message you
)

# Register message handler — called when a message arrives
def handle_incoming(message: LXMF.LXMessage):
    sender = RNS.prettyhex(message.source_hash)
    payload = message.content  # bytes
    timestamp = message.timestamp
    # Your application logic here

router.register_delivery_callback(handle_incoming)

print("Node running. Ctrl+C to stop.")
```

## Sending a Social Post

```python
import msgpack  # pip install msgpack

def send_post(router, local_node, content: str, reply_to: str = None):
    """Send a social post via LXMF broadcast."""

    # Build structured payload using msgpack for compact binary encoding
    payload_data = {
        "t": "post",           # post type: post | reply | repost
        "c": content,          # text content
        "r": reply_to,         # lxmf_hash of parent post, or None
        "f": 0,                # flags bitmask
    }
    payload = msgpack.packb(payload_data, use_bin_type=True)

    # LXMF broadcast destination (sends to all nodes, not a specific peer)
    # In practice for a social feed, you send to your followers' addresses
    # For MVP: send to the channel broadcast destination
    # See LXMF docs for group/broadcast patterns

    # For direct delivery to a known follower:
    dest_hash = bytes.fromhex(follower_address)
    dest = RNS.Destination(
        None,
        RNS.Destination.OUT,
        RNS.Destination.SINGLE,
        "lxmf",
        "delivery"
    )
    dest.set_default_app_data(dest_hash)

    lxm = LXMF.LXMessage(
        dest,
        local_node,
        payload,
        title="",
        desired_method=LXMF.LXMessage.PROPAGATED  # Use store-and-forward
    )
    router.handle_outbound(lxm)
    return RNS.prettyhex(lxm.hash)  # Returns message hash for deduplication
```

## Sending a Reaction

```python
def send_reaction(router, local_node, post_hash: str, emoji_index: int, target_address: str):
    """Send a reaction packet — tiny 5-byte payload."""

    payload_data = {
        "t": "react",
        "p": post_hash[:8],   # First 8 chars of post hash (4 bytes)
        "e": emoji_index,     # 0-7 for MVP emoji set
    }
    payload = msgpack.packb(payload_data, use_bin_type=True)

    # Send to the post author's address
    dest_hash = bytes.fromhex(target_address)
    dest = RNS.Destination(
        None, RNS.Destination.OUT, RNS.Destination.SINGLE, "lxmf", "delivery"
    )
    dest.set_default_app_data(dest_hash)

    lxm = LXMF.LXMessage(
        dest, local_node, payload, title="",
        desired_method=LXMF.LXMessage.PROPAGATED
    )
    router.handle_outbound(lxm)
```

## Parsing Incoming Messages

```python
import msgpack
from models import Post, Reaction, save_post_if_new
from sqlmodel import Session

def handle_incoming(message: LXMF.LXMessage):
    """Called by LXMF router when a message arrives."""

    sender_key = RNS.prettyhex(message.source_hash)
    timestamp = message.timestamp
    lxmf_hash = RNS.prettyhex(message.hash)

    try:
        data = msgpack.unpackb(message.content, raw=False)
    except Exception:
        return  # Not a MeshSocial message, ignore

    msg_type = data.get("t", "")

    with Session(engine) as session:
        if msg_type == "post":
            post = Post(
                lxmf_hash=lxmf_hash,
                author_key=sender_key,
                timestamp=timestamp,
                post_type="post",
                reply_to=data.get("r"),
                content=data.get("c", ""),
                flags=data.get("f", 0),
            )
            is_new = save_post_if_new(session, post)
            if is_new:
                # Update profile last_seen
                upsert_profile(session, sender_key)
                # Notify WebSocket clients (registered callback)
                websocket_broadcast({"type": "new_post", "post": post.dict()})

        elif msg_type == "react":
            post_ref = data.get("p", "")
            emoji_index = data.get("e", 0)
            reaction = Reaction(
                post_id=post_ref,
                sender_key=sender_key,
                emoji_index=emoji_index,
            )
            # INSERT OR IGNORE equivalent
            try:
                session.add(reaction)
                session.commit()
                websocket_broadcast({"type": "reaction", "post_id": post_ref})
            except Exception:
                session.rollback()
```

## Getting Visible Peers

```python
def get_network_peers():
    """Returns list of recently-seen nodes for the network status page."""
    peers = []
    for dest_hash, path_time in RNS.Transport.destination_table.items():
        address = RNS.prettyhex(dest_hash)
        peers.append({
            "address": address,
            "last_seen": path_time,
        })
    return peers
```

## Important: Running in Async Context

FastAPI is async. Reticulum callbacks run in their own threads. Bridge between
them using `asyncio.run_coroutine_threadsafe`:

```python
import asyncio

# Store the event loop at startup
_loop: asyncio.AbstractEventLoop = None

@app.on_event("startup")
async def startup():
    global _loop
    _loop = asyncio.get_event_loop()
    init_db()
    start_reticulum()  # Starts in background thread

def websocket_broadcast(data: dict):
    """Called from Reticulum thread, posts to async event loop."""
    if _loop:
        asyncio.run_coroutine_threadsafe(
            broadcast_to_all_clients(data),
            _loop
        )

async def broadcast_to_all_clients(data: dict):
    """Called in async context, sends to all WebSocket connections."""
    import json
    message = json.dumps(data)
    for ws in connected_websockets:  # set maintained by ws endpoint
        try:
            await ws.send_text(message)
        except Exception:
            connected_websockets.discard(ws)
```

## Testing Without Hardware (Phase 1)

Reticulum's AutoInterface uses UDP multicast to discover other RNS instances on
the local network. Run the app in two terminals and they will find each other
automatically — no configuration needed.

Verify connectivity:
```bash
# Terminal 1: run the app
uvicorn main:app --reload --port 8080

# Terminal 2: run a second instance on different port
uvicorn main:app --reload --port 8081

# Both instances will log: "AutoInterface: Discovered peer at 127.0.0.1"
```

Send a post from the first, verify it appears in the second's `/api/feed`.

## Reticulum Config for RNode (Phase 2)

When physical hardware is available, add to `~/.reticulum/config`:

```
[[RNode LoRa]]
  type = RNodeInterface
  interface_enabled = True
  port = /dev/ttyUSB0          # Linux; macOS: /dev/cu.usbserial-*
  frequency = 915000000        # 915 MHz (US ISM band)
  bandwidth = 125000           # 125 kHz bandwidth
  txpower = 14                 # 14 dBm (legal, conservative)
  spreadingfactor = 9          # SF9: good balance of range and speed
  codingrate = 5               # CR 4/5
```

No application code changes needed. Reticulum handles the rest.
