"""Password handling. Uses only what comes with Python."""
import hashlib
import secrets
import time

MAX_TRIES = 5
LOCK_SECONDS = 300
failed_logins: dict[str, list[float]] = {}  # username -> times of recent wrong passwords


def hash_password(password: str) -> str:
    """Turns a password into something we can store. It can't be turned back."""
    salt = secrets.token_bytes(16)  # random, so two same passwords look different
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(":")
    attempt = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return secrets.compare_digest(attempt.hex(), digest)


def too_many_tries(username: str) -> bool:
    """Stops someone from guessing passwords over and over."""
    recent = [t for t in failed_logins.get(username, []) if time.time() - t < LOCK_SECONDS]
    failed_logins[username] = recent
    return len(recent) >= MAX_TRIES


def remember_failure(username: str) -> None:
    failed_logins.setdefault(username, []).append(time.time())
