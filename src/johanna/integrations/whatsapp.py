"""WhatsApp delivery through CallMeBot (owner decision 2026-12-11: free, messages to your own
number). Standard library only; no new dependency.

CallMeBot sends a WhatsApp message to a phone that registered with it: the user messages the
CallMeBot bot once and receives a personal API key, which they save in their Johanna profile.
The request is a single HTTPS GET with the phone, the text and the key.

Privacy: the phone number and the message text pass through CallMeBot's servers (the owner
accepted this). The API key and the phone are never logged; failures are reported as short
codes. ``send`` never raises, so a delivery problem can never affect analysis, risk or the
journal. Nothing here can place, modify or close an order.
"""

from __future__ import annotations

import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

LOGGER = logging.getLogger(__name__)

ENDPOINT = "https://api.callmebot.com/whatsapp.php"
SETUP_URL = "https://www.callmebot.com/blog/free-api-whatsapp-messages/"
TIMEOUT_SECONDS = 15
MAX_TEXT = 1000
# E.164: a plus sign, a country code and at most 15 digits in total (spaces are removed first).
_PHONE = re.compile(r"^\+[1-9]\d{7,14}$")
_KEY = re.compile(r"^[A-Za-z0-9_-]{4,64}$")

# transport(url) -> (http_status, body_text); replaced in tests so nothing reaches the network
Transport = Callable[[str], tuple[int, str]]


def normalise_phone(value: object) -> str | None:
    """``+27 82 123 4567`` -> ``+27821234567``; None when it is not an E.164 number."""
    if not isinstance(value, str):
        return None
    compact = re.sub(r"[\s\-().]", "", value.strip())
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    return compact if _PHONE.match(compact) else None


def valid_key(value: object) -> bool:
    return isinstance(value, str) and bool(_KEY.match(value.strip()))


def masked_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    return phone[:3] + "•" * max(0, len(phone) - 6) + phone[-3:]


def _urllib_transport(url: str) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "Johanna/1.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
        return response.status, response.read(4096).decode("utf-8", "replace")


class CallMeBotClient:
    def __init__(self, transport: Transport | None = None) -> None:
        self._transport = transport or _urllib_transport

    def send(self, phone: str, apikey: str, text: str) -> tuple[bool, str]:
        """(True, "sent") or (False, short error code). Never raises."""
        number = normalise_phone(phone)
        if number is None:
            return False, "invalid_phone"
        if not valid_key(apikey):
            return False, "invalid_key"
        body = str(text)[:MAX_TEXT]
        query = urllib.parse.urlencode(
            {"phone": number, "text": body, "apikey": apikey.strip()},
            quote_via=urllib.parse.quote,
        )
        try:
            status, reply = self._transport(f"{ENDPOINT}?{query}")
        except urllib.error.HTTPError as exc:
            return False, f"http_{exc.code}"
        except (urllib.error.URLError, TimeoutError, OSError):
            return False, "network_error"
        except Exception:  # noqa: BLE001 - a delivery failure never propagates
            LOGGER.exception("WhatsApp delivery failed unexpectedly")
            return False, "unexpected_error"
        if status != 200:
            return False, f"http_{status}"
        lowered = reply.lower()
        # CallMeBot answers 200 with an explanatory page for a wrong key or an unregistered phone
        if "apikey is invalid" in lowered or "invalid apikey" in lowered:
            return False, "key_rejected"
        if "not registered" in lowered or "you need to get" in lowered:
            return False, "phone_not_registered"
        return True, "sent"
