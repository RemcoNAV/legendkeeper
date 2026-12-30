"""Google sign-in for the connector. Same approach as the Veldara wiki connector.

Google signs the person in and gives Claude an access token. Claude sends that
token with every request, and this app asks Google who it belongs to.
"""

import logging

import httpx2
from mcp.server.auth.provider import AccessToken

GOOGLE = "https://accounts.google.com"
TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"

logger = logging.getLogger("connector")


async def ask_google(token):
    """Return what Google says about an access token, or None if it is not valid."""
    async with httpx2.AsyncClient(timeout=5) as client:
        # In the body, because addresses end up in logs and tokens must not.
        response = await client.post(TOKENINFO_URL, data={"access_token": token})
    return response.json() if response.status_code == 200 else None


class GoogleTokenVerifier:
    """Accept only tokens that Google made for this connector and an invited person."""

    def __init__(self, client_id, allowed_emails):
        self.client_id = client_id
        self.allowed_emails = allowed_emails

    async def verify_token(self, token):
        try:
            info = await ask_google(token)
        except (httpx2.HTTPError, ValueError) as error:
            return self._refuse(f"Google could not be asked ({type(error).__name__})")
        if not info:
            return self._refuse("Google does not recognise the token")
        # Without this check, a token that another app got from the same person would work here.
        if info.get("aud") != self.client_id:
            return self._refuse("the token was made for another app")
        if str(info.get("email_verified")).lower() != "true":
            return self._refuse("the token has no verified email address")
        email = info.get("email", "").lower()
        if email not in self.allowed_emails:
            return self._refuse("the person is not invited")
        try:
            expires_at = int(info["exp"])
        except (KeyError, ValueError):
            return self._refuse("the token has no end time")
        return AccessToken(
            token=token,
            client_id=self.client_id,
            scopes=info.get("scope", "").split(),
            expires_at=expires_at,
            subject=info.get("sub"),
            claims={"iss": GOOGLE, "email": email},
        )

    def _refuse(self, reason):
        # The reason only: no token and no email address in the logs.
        logger.warning("Refused a request: %s", reason)
