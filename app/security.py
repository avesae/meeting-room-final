import hashlib
import hmac
import secrets


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 300_000)
    return salt + ":" + digest.hex()


def password_ok(password: str, stored: str) -> bool:
    return hmac.compare_digest(stored, password_hash(password, stored.split(":", 1)[0]))
