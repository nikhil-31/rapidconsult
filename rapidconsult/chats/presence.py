"""Online presence, kept in Redis.

Three things are tracked:

* **Online users** - a set of user ids plus a per-user ``heartbeat`` key that
  expires after ``ttl`` seconds. A user counts as online only while both exist,
  so a server that died without running ``disconnect`` cannot leave a user
  online for longer than the heartbeat ttl.
* **Notification connections per user** - a sorted set of channel names scored
  by the time they were last seen. One user can have several tabs / devices
  open; the user is marked offline only when the last live connection closes.
* **Conversation viewers** - per Mongo conversation, the chat sockets currently
  open on it. Used to skip push notifications for people who are looking at
  the conversation.
"""

import time

import redis
from django.conf import settings
from django.utils import timezone

r = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)

ONLINE_USERS_KEY = "presence:users"

# A notification connection that has not sent a heartbeat for this long is
# treated as gone (the client sends one every 20 seconds).
CONNECTION_STALE_SECONDS = 90
# A chat socket that has shown no activity for this long no longer counts as
# "viewing" the conversation. Chat sockets have no heartbeat of their own, so
# this is generous; ``get_conversation_viewer_ids`` additionally requires the
# user to be online.
VIEWER_STALE_SECONDS = 6 * 60 * 60


def _connections_key(user_id) -> str:
    return f"presence:user:{user_id}:connections"


def _viewers_key(conversation_id) -> str:
    return f"presence:conversation:{conversation_id}:viewers"


def mark_online(user_id: str, ttl: int = 60):
    """
    Mark user as online in Redis.
    Also set an expiring key that acts like a heartbeat.
    """
    user_id = str(user_id)
    r.sadd(ONLINE_USERS_KEY, user_id)
    r.set(f"presence:user:{user_id}:last_seen", timezone.now().isoformat())
    r.set(f"presence:user:{user_id}:heartbeat", "1", ex=ttl)


def mark_offline(user_id: str):
    """
    Mark user as offline, but keep last_seen for history.
    """
    user_id = str(user_id)
    r.srem(ONLINE_USERS_KEY, user_id)
    r.set(f"presence:user:{user_id}:last_seen", timezone.now().isoformat())
    r.delete(f"presence:user:{user_id}:heartbeat")


def heartbeat(user_id: str, ttl: int = 60, connection_id: str | None = None):
    """
    Refresh the heartbeat key to keep the user online.
    Call this periodically from the frontend (ping).

    With ``connection_id`` the connection is also kept alive in the user's
    connection set, and a user whose heartbeat had lapsed (e.g. a throttled
    background tab) is put back online.
    """
    user_id = str(user_id)
    if connection_id is not None:
        key = _connections_key(user_id)
        r.zadd(key, {connection_id: time.time()})
        r.expire(key, CONNECTION_STALE_SECONDS * 2)
        r.sadd(ONLINE_USERS_KEY, user_id)
    if r.sismember(ONLINE_USERS_KEY, user_id):
        r.set(f"presence:user:{user_id}:heartbeat", "1", ex=ttl)


def get_online_users():
    """Return list of currently online users."""
    return list(r.smembers(ONLINE_USERS_KEY))


def is_online(user_id: str) -> bool:
    """
    A user is online if they’re in the set AND their heartbeat key exists.
    """
    user_id = str(user_id)
    return bool(
        r.sismember(ONLINE_USERS_KEY, user_id)
        and r.exists(f"presence:user:{user_id}:heartbeat")
    )


def get_last_seen(user_id: str):
    """Return last seen timestamp if exists."""
    return r.get(f"presence:user:{user_id}:last_seen")


# Notification connections per user
# ------------------------------------------------------------------------------
def _live_connection_count(user_id: str) -> int:
    key = _connections_key(user_id)
    r.zremrangebyscore(key, "-inf", time.time() - CONNECTION_STALE_SECONDS)
    return r.zcard(key)


def add_connection(user_id: str, connection_id: str, ttl: int = 60) -> int:
    """Register one open notification socket and mark the user online.

    Returns the number of live connections the user now has.
    """
    user_id = str(user_id)
    key = _connections_key(user_id)
    r.zadd(key, {connection_id: time.time()})
    r.expire(key, CONNECTION_STALE_SECONDS * 2)
    mark_online(user_id, ttl=ttl)
    return _live_connection_count(user_id)


def remove_connection(user_id: str, connection_id: str) -> int:
    """Forget one notification socket.

    Returns the number of live connections left. When it is ``0`` the user has
    been marked offline; otherwise the user stays online.
    """
    user_id = str(user_id)
    r.zrem(_connections_key(user_id), connection_id)
    remaining = _live_connection_count(user_id)
    if remaining == 0:
        mark_offline(user_id)
    return remaining


def connection_count(user_id: str) -> int:
    return _live_connection_count(str(user_id))


# Conversation viewers
# ------------------------------------------------------------------------------
def _viewer_member(user_id, connection_id) -> str:
    return f"{user_id}:{connection_id}"


def add_conversation_viewer(conversation_id: str, user_id: str, connection_id: str):
    """Record that ``user_id`` has a chat socket open on the conversation."""
    key = _viewers_key(conversation_id)
    r.zadd(key, {_viewer_member(user_id, connection_id): time.time()})
    r.expire(key, VIEWER_STALE_SECONDS)


# Activity on the socket keeps the viewer entry fresh.
touch_conversation_viewer = add_conversation_viewer


def remove_conversation_viewer(conversation_id: str, user_id: str, connection_id: str):
    r.zrem(_viewers_key(conversation_id), _viewer_member(user_id, connection_id))


def get_conversation_viewer_ids(conversation_id: str, require_online: bool = True) -> set[str]:
    """User ids (as strings) with a chat socket open on the conversation.

    Entries older than ``VIEWER_STALE_SECONDS`` are dropped. With
    ``require_online`` (the default) a viewer must also be online, so an entry
    left behind by a server crash stops suppressing pushes once that user's
    heartbeat lapses.
    """
    key = _viewers_key(conversation_id)
    r.zremrangebyscore(key, "-inf", time.time() - VIEWER_STALE_SECONDS)
    user_ids = {member.split(":", 1)[0] for member in r.zrange(key, 0, -1)}
    if require_online:
        user_ids = {user_id for user_id in user_ids if is_online(user_id)}
    return user_ids
