"""Reticulum/LXMF interface — identity, messaging, event bridging."""

import asyncio
import os
import time
from typing import Callable, Optional

import msgpack
import RNS
import LXMF
from sqlmodel import Session

from models import (
    Post, Reaction, engine, save_post_if_new, upsert_profile, EMOJI_SET
)

IDENTITY_PATH = os.path.expanduser(
    os.environ.get("MESHSOCIAL_IDENTITY", "~/.meshsocial_identity")
)
LXMF_STORAGE = os.path.expanduser(
    os.environ.get("MESHSOCIAL_LXMF", "~/.meshsocial_lxmf")
)

# Module-level state
_reticulum: Optional[RNS.Reticulum] = None
_identity: Optional[RNS.Identity] = None
_router: Optional[LXMF.LXMRouter] = None
_local_node = None
_loop: Optional[asyncio.AbstractEventLoop] = None
_ws_broadcast: Optional[Callable] = None


def get_identity() -> Optional[RNS.Identity]:
    return _identity


def get_address() -> str:
    """Return this node's hex address."""
    if _identity:
        return RNS.prettyhexrep(_identity.hash)
    return ""


def start(loop: asyncio.AbstractEventLoop, ws_broadcast: Callable):
    """Initialize Reticulum, LXMF, and register message handler.

    Args:
        loop: The asyncio event loop for bridging thread callbacks.
        ws_broadcast: Async callable(data: dict) to notify WebSocket clients.
    """
    global _reticulum, _identity, _router, _local_node, _loop, _ws_broadcast
    _loop = loop
    _ws_broadcast = ws_broadcast

    _reticulum = RNS.Reticulum()

    # Load or create persistent identity
    if os.path.exists(IDENTITY_PATH):
        _identity = RNS.Identity.from_file(IDENTITY_PATH)
    else:
        _identity = RNS.Identity()
        _identity.to_file(IDENTITY_PATH)

    RNS.log(f"MeshSocial address: {RNS.prettyhexrep(_identity.hash)}")

    # LXMF router
    os.makedirs(LXMF_STORAGE, exist_ok=True)
    _router = LXMF.LXMRouter(storagepath=LXMF_STORAGE, identity=_identity)

    # Register delivery identity (our inbox)
    _local_node = _router.register_delivery_identity(
        _identity,
        display_name="MeshSocial Node",
    )

    # Set incoming message callback
    _router.register_delivery_callback(_handle_incoming)

    RNS.log("MeshSocial Reticulum layer started")


def _notify_ws(data: dict):
    """Bridge from Reticulum thread to async WebSocket broadcast."""
    if _loop and _ws_broadcast:
        asyncio.run_coroutine_threadsafe(_ws_broadcast(data), _loop)


def _handle_incoming(message):
    """Called by LXMF when a message arrives (runs in Reticulum thread)."""
    try:
        sender_key = RNS.prettyhexrep(message.source_hash)
        timestamp = message.timestamp
        lxmf_hash = RNS.prettyhexrep(message.hash)

        data = msgpack.unpackb(message.content, raw=False)
    except Exception:
        return  # Not a MeshSocial payload

    msg_type = data.get("t", "")

    with Session(engine) as session:
        if msg_type in ("post", "reply", "repost"):
            post = Post(
                lxmf_hash=lxmf_hash,
                author_key=sender_key,
                timestamp=timestamp,
                post_type=msg_type,
                reply_to=data.get("r"),
                content=data.get("c", ""),
                flags=data.get("f", 0),
                media_hash=data.get("m"),
            )
            is_new = save_post_if_new(session, post)
            if is_new:
                upsert_profile(session, sender_key)
                _notify_ws({
                    "type": "new_post",
                    "post": {
                        "lxmf_hash": post.lxmf_hash,
                        "author_key": post.author_key,
                        "timestamp": post.timestamp,
                        "post_type": post.post_type,
                        "reply_to": post.reply_to,
                        "content": post.content,
                    },
                })

        elif msg_type == "react":
            post_ref = data.get("p", "")
            emoji_index = data.get("e", 0)
            # Deduplicate: same sender + same post + same emoji
            reaction = Reaction(
                post_id=post_ref,
                sender_key=sender_key,
                emoji_index=emoji_index,
            )
            try:
                session.add(reaction)
                session.commit()
                _notify_ws({
                    "type": "reaction",
                    "post_id": post_ref,
                    "emoji_index": emoji_index,
                })
            except Exception:
                session.rollback()

        # Update profile last_seen for any message type
        upsert_profile(session, sender_key)


def send_post(content: str, post_type: str = "post",
              reply_to: Optional[str] = None) -> Optional[str]:
    """Create and broadcast a social post. Returns lxmf_hash or None."""
    if not _router or not _local_node or not _identity:
        return None

    payload_data = {
        "t": post_type,
        "c": content,
        "r": reply_to,
        "f": 0,
    }
    payload = msgpack.packb(payload_data, use_bin_type=True)

    # For Phase 1: announce ourselves so other nodes can discover us,
    # and save the post locally. Direct delivery to specific peers
    # happens via LXMF propagation.
    _local_node.announce()

    # Save our own post locally
    lxmf_hash = RNS.prettyhexrep(RNS.Identity.full_hash(payload))
    post = Post(
        lxmf_hash=lxmf_hash,
        author_key=get_address(),
        timestamp=time.time(),
        post_type=post_type,
        reply_to=reply_to,
        content=content,
        flags=0,
        transport_hint="local",
    )
    with Session(engine) as session:
        is_new = save_post_if_new(session, post)

    if is_new:
        _notify_ws({
            "type": "new_post",
            "post": {
                "lxmf_hash": post.lxmf_hash,
                "author_key": post.author_key,
                "timestamp": post.timestamp,
                "post_type": post.post_type,
                "reply_to": post.reply_to,
                "content": post.content,
            },
        })

    return lxmf_hash


def send_reaction(post_hash: str, emoji_index: int) -> bool:
    """Send a reaction to a post. Returns True on success."""
    if not _router or not _local_node or not _identity:
        return False

    # Save reaction locally
    with Session(engine) as session:
        reaction = Reaction(
            post_id=post_hash,
            sender_key=get_address(),
            emoji_index=emoji_index,
        )
        try:
            session.add(reaction)
            session.commit()
            _notify_ws({
                "type": "reaction",
                "post_id": post_hash,
                "emoji_index": emoji_index,
            })
        except Exception:
            session.rollback()
            return False

    return True


def get_network_peers() -> list[dict]:
    """Return list of known peers from Reticulum transport table."""
    peers = []
    if not _reticulum:
        return peers

    # Known destinations from the path table
    if hasattr(RNS.Transport, "destination_table"):
        for dest_hash in RNS.Transport.destination_table:
            address = RNS.prettyhexrep(dest_hash)
            peers.append({"address": address})

    return peers
