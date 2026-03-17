"""Feed assembly — following feed, popular feed, helpers."""

import time

from sqlmodel import Session, select, func, col

from models import Post, Reaction, Follow, Profile, Seen, engine, EMOJI_SET


def get_following_feed(session: Session, limit: int = 50) -> list[dict]:
    """Return chronological posts from followed authors."""
    follow_keys = [
        f.following_key
        for f in session.exec(select(Follow)).all()
    ]
    if not follow_keys:
        # If not following anyone, show all posts
        posts = session.exec(
            select(Post).order_by(col(Post.timestamp).desc()).limit(limit)
        ).all()
    else:
        posts = session.exec(
            select(Post)
            .where(Post.author_key.in_(follow_keys))  # type: ignore[union-attr]
            .order_by(col(Post.timestamp).desc())
            .limit(limit)
        ).all()

    return [_post_to_dict(session, p) for p in posts]


def get_popular_feed(session: Session, limit: int = 20) -> list[dict]:
    """Return posts from last 24h ordered by reaction count."""
    cutoff = time.time() - 86400

    # Get posts from last 24h with reaction counts
    posts = session.exec(
        select(Post)
        .where(Post.received_at > cutoff)
        .order_by(col(Post.timestamp).desc())
        .limit(limit)
    ).all()

    # Attach reaction counts and sort by total reactions
    result = [_post_to_dict(session, p) for p in posts]
    result.sort(key=lambda x: x["reaction_total"], reverse=True)
    return result


def get_all_feed(session: Session, limit: int = 50) -> list[dict]:
    """Return all posts chronologically (fallback when following list empty)."""
    posts = session.exec(
        select(Post).order_by(col(Post.timestamp).desc()).limit(limit)
    ).all()
    return [_post_to_dict(session, p) for p in posts]


def get_reaction_counts(session: Session, post_hash: str) -> dict[int, int]:
    """Return {emoji_index: count} for a post."""
    reactions = session.exec(
        select(Reaction).where(Reaction.post_id == post_hash)
    ).all()
    counts: dict[int, int] = {}
    for r in reactions:
        counts[r.emoji_index] = counts.get(r.emoji_index, 0) + 1
    return counts


def _post_to_dict(session: Session, post: Post) -> dict:
    """Convert a Post to a template-friendly dict with profile + reactions."""
    # Look up display name
    profile = session.exec(
        select(Profile).where(Profile.node_key == post.author_key)
    ).first()
    display_name = (
        profile.display_name if profile and profile.display_name
        else post.author_key[:12]
    )

    # Reaction counts
    counts = get_reaction_counts(session, post.lxmf_hash)
    reaction_total = sum(counts.values())

    # Format reactions as list of {emoji, count}
    reactions = [
        {"emoji": EMOJI_SET[idx], "index": idx, "count": cnt}
        for idx, cnt in sorted(counts.items())
        if idx < len(EMOJI_SET)
    ]

    return {
        "lxmf_hash": post.lxmf_hash,
        "author_key": post.author_key,
        "display_name": display_name,
        "timestamp": post.timestamp,
        "post_type": post.post_type,
        "reply_to": post.reply_to,
        "content": post.content,
        "reactions": reactions,
        "reaction_total": reaction_total,
    }
