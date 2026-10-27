from __future__ import annotations

from typing import Any

import httpx


class PlaidError(Exception):
    """A structured Plaid API error (error_code/error_type from the JSON body)."""

    def __init__(self, status: int, error_type: str, error_code: str, message: str):
        self.status = status
        self.error_type = error_type
        self.error_code = error_code
        super().__init__(f"{error_type}/{error_code}: {message}")


class PlaidClient:
    """Thin async wrapper over Plaid's JSON-over-POST API.

    Deliberately not the plaid-python SDK: it's synchronous and we only need a
    handful of endpoints; raw httpx keeps the respx test pattern from ai-picks.
    """

    def __init__(self, base_url: str, client_id: str, secret: str, timeout: float = 90.0):
        self._client_id = client_id
        self._secret = secret
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout)

    async def __aenter__(self) -> "PlaidClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._client.aclose()

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        payload = {"client_id": self._client_id, "secret": self._secret, **body}
        r = await self._client.post(path, json=payload)
        if r.status_code >= 400:
            try:
                err = r.json()
            except ValueError:
                err = {}
            raise PlaidError(
                r.status_code,
                err.get("error_type", "UNKNOWN"),
                err.get("error_code", "UNKNOWN"),
                err.get("error_message", r.text[:200]),
            )
        return r.json()

    # ---------- Link ----------

    async def create_link_token(self, *, access_token: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "user": {"client_user_id": "finance-quest"},
            "client_name": "Finance Quest",
            "language": "en",
            "country_codes": ["US"],
        }
        if access_token:
            # Update mode: re-authenticate an existing Item; no products key.
            body["access_token"] = access_token
        else:
            body["products"] = ["transactions"]
        return await self._post("/link/token/create", body)

    async def exchange_public_token(self, public_token: str) -> dict[str, Any]:
        return await self._post("/item/public_token/exchange", {"public_token": public_token})

    # ---------- Item / accounts ----------

    async def get_item(self, access_token: str) -> dict[str, Any]:
        return await self._post("/item/get", {"access_token": access_token})

    async def get_institution(self, institution_id: str) -> dict[str, Any]:
        return await self._post(
            "/institutions/get_by_id",
            {"institution_id": institution_id, "country_codes": ["US"]},
        )

    async def get_accounts(self, access_token: str) -> dict[str, Any]:
        return await self._post("/accounts/get", {"access_token": access_token})

    async def get_balances(self, access_token: str) -> dict[str, Any]:
        return await self._post("/accounts/balance/get", {"access_token": access_token})

    async def remove_item(self, access_token: str) -> dict[str, Any]:
        return await self._post("/item/remove", {"access_token": access_token})

    # ---------- Transactions ----------

    async def transactions_sync(
        self, access_token: str, cursor: str | None, count: int = 500
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"access_token": access_token, "count": count}
        if cursor:
            body["cursor"] = cursor
        return await self._post("/transactions/sync", body)

    async def recurring_get(self, access_token: str) -> dict[str, Any]:
        return await self._post("/transactions/recurring/get", {"access_token": access_token})

    # ---------- Sandbox helpers (live tests only) ----------

    async def sandbox_public_token(
        self, institution_id: str = "ins_109508", products: list[str] | None = None
    ) -> dict[str, Any]:
        return await self._post(
            "/sandbox/public_token/create",
            {"institution_id": institution_id, "initial_products": products or ["transactions"]},
        )

    async def sandbox_reset_login(self, access_token: str) -> dict[str, Any]:
        return await self._post("/sandbox/item/reset_login", {"access_token": access_token})
