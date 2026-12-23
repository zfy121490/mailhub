"""Credentials live in Windows Credential Manager. Long values are split because one entry holds about 1,200 characters."""
import keyring

SERVICE = "MailHub"
CHUNK = 1000


def get(name: str) -> str | None:
    n = keyring.get_password(SERVICE, f"{name}#n")
    if n is None:
        return None
    parts = [keyring.get_password(SERVICE, f"{name}#{i}") for i in range(int(n))]
    return None if None in parts else "".join(parts)


def put(name: str, value: str) -> None:
    old = int(keyring.get_password(SERVICE, f"{name}#n") or 0)
    parts = [value[i:i + CHUNK] for i in range(0, len(value), CHUNK)] or [""]
    for i, p in enumerate(parts):
        keyring.set_password(SERVICE, f"{name}#{i}", p)
    keyring.set_password(SERVICE, f"{name}#n", str(len(parts)))
    for i in range(len(parts), old):
        keyring.delete_password(SERVICE, f"{name}#{i}")


def delete(name: str) -> bool:
    n = keyring.get_password(SERVICE, f"{name}#n")
    if n is None:
        return False
    for i in range(int(n)):
        try:
            keyring.delete_password(SERVICE, f"{name}#{i}")
        except keyring.errors.PasswordDeleteError:
            pass
    keyring.delete_password(SERVICE, f"{name}#n")
    return True
