"""MeshSocial data models — 5 SQLModel tables + init/dedup helpers."""

import os
import time
from typing import Optional

from sqlmodel import Field, Session, SQLModel, create_engine, select, text

DATABASE_URL = f"sqlite:///{os.environ.get('MESHSOCIAL_DB', 'posts.db')}"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})

EMOJI_SET = ["❤️", "🔥", "👍", "😂", "😮", "😢", "👎", "🤝"]


class Post(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    lxmf_hash: str = Field(index=True, unique=True)
    author_key: str = Field(index=True)
    timestamp: float = Field(index=True)
    post_type: str = Field(default="post")  # post | reply | repost
    reply_to: Optional[str] = Field(default=None, index=True)
    content: str
    flags: int = Field(default=0)
    media_hash: Optional[str] = Field(default=None)
    received_at: float = Field(default_factory=time.time)
    transport_hint: str = Field(default="unknown")


class Reaction(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    post_id: str = Field(index=True)
    sender_key: str
    emoji_index: int
    received_at: float = Field(default_factory=time.time)


class Follow(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    following_key: str = Field(index=True, unique=True)
    display_name: Optional[str] = None
    added_at: float = Field(default_factory=time.time)


class Profile(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    node_key: str = Field(index=True, unique=True)
    display_name: Optional[str] = None
    bio: Optional[str] = None
    last_seen: float = Field(default_factory=time.time)
    last_transport: str = Field(default="unknown")


class Seen(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    post_id: str = Field(index=True, unique=True)
    seen_at: float = Field(default_factory=time.time)


def init_db():
    """Create all tables and enable WAL mode."""
    SQLModel.metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
        conn.execute(text("PRAGMA synchronous=NORMAL"))
        conn.commit()


def save_post_if_new(session: Session, post: Post) -> bool:
    """Insert post if lxmf_hash is not already present. Returns True if new."""
    existing = session.exec(
        select(Post).where(Post.lxmf_hash == post.lxmf_hash)
    ).first()
    if existing:
        return False
    session.add(post)
    session.commit()
    return True


def upsert_profile(session: Session, node_key: str,
                   display_name: Optional[str] = None,
                   bio: Optional[str] = None,
                   transport: str = "unknown"):
    """Update existing profile or create a new one."""
    existing = session.exec(
        select(Profile).where(Profile.node_key == node_key)
    ).first()
    if existing:
        if display_name is not None:
            existing.display_name = display_name
        if bio is not None:
            existing.bio = bio
        existing.last_seen = time.time()
        existing.last_transport = transport
        session.add(existing)
    else:
        session.add(Profile(
            node_key=node_key,
            display_name=display_name,
            bio=bio,
            last_transport=transport,
        ))
    session.commit()
