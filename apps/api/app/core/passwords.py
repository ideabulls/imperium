import secrets

from app.core.errors import ApiError

# No look-alike characters (0/O, 1/l/I), so a password read aloud or copied by
# hand from Bimad's screen is typed correctly.
_ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_COMMON = {
    "password1",
    "password12",
    "password123",
    "1234567890",
    "qwerty1234",
    "imperium123",
    "afroshine1",
    "afroshine123",
    "welcome123",
    "letmein123",
}


def temporary_password() -> str:
    while True:
        p = "".join(secrets.choice(_ALPHABET) for _ in range(12))
        if any(c.isdigit() for c in p) and any(c.isalpha() for c in p):
            return p


def check_new_password(password: str) -> None:
    if len(password) < 10:
        raise ApiError(422, "weak_password", "Use at least 10 characters")
    if not any(c.isdigit() for c in password) or not any(c.isalpha() for c in password):
        raise ApiError(422, "weak_password", "Use both letters and numbers")
    if password.lower() in _COMMON:
        raise ApiError(422, "weak_password", "That password is too common")
