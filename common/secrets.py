"""Retrieve secrets from macOS Keychain instead of environment variables."""

import subprocess

_SENTINEL = object()


def get_keychain_secret(service: str, account: str, default=_SENTINEL) -> str:
    """Fetch a password from the default macOS Keychain.

    Args:
        service: The Keychain service name (e.g. "ALPACA_PAPER").
        account: The account / key name (e.g. "API_KEY").
        default: Value to return if the secret is not found.
                 If omitted, KeyError is raised on missing secrets.

    Returns:
        The secret string.

    Raises:
        KeyError: If the secret is not found and no default was provided.
        RuntimeError: If the security command fails for another reason.
    """
    result = subprocess.run(
        ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        stderr = result.stderr.strip()
        if "could not be found" in stderr or "SecKeychainSearchCopyNext" in stderr:
            if default is not _SENTINEL:
                return default
            raise KeyError(
                f"Keychain secret not found for service={service!r}, account={account!r}"
            )
        raise RuntimeError(
            f"security command failed (rc={result.returncode}): {stderr}"
        )

    return result.stdout.strip()
