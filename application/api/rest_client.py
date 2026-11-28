from MySpaceShared.api.rest_client import (
    ApiError,
    AuthenticationError,
    BackendUnreachableError,
    RestClientError,
)
from MySpaceShared.api.rest_client import (
    RestClient as BaseRestClient,
)


class RestClient(BaseRestClient):
    def __init__(
        self,
        base_url=None,
        token_store=None,
        timeout: float = 15.0,
        trust_proxy: bool | None = None,
    ):
        super().__init__(
            app_name="mymoney",
            base_url=base_url,
            token_store=token_store,
            timeout=timeout,
            trust_proxy=trust_proxy,
        )

    def list_resources(self, **params) -> list:
        return self._request("GET", "/api/v1/resources/", params=params)

    def create_resource(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/resources/", json=payload)

    def delete_resource(self, resource_id: int) -> None:
        self._request("DELETE", f"/api/v1/resources/{resource_id}/")

    def list_accounts(self, **params) -> list:
        return self._request("GET", "/api/v1/accounts/", params=params)

    def create_account(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/accounts/", json=payload)

    def update_account(self, account_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/api/v1/accounts/{account_id}/", json=payload)

    def delete_account(self, account_id: int) -> None:
        self._request("DELETE", f"/api/v1/accounts/{account_id}/")

    def list_transactions(self, **params) -> list:
        return self._request("GET", "/api/v1/transactions/", params=params)

    def create_transaction(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/transactions/", json=payload)

    def update_transaction(self, tx_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/api/v1/transactions/{tx_id}/", json=payload)

    def delete_transaction(self, tx_id: int) -> None:
        self._request("DELETE", f"/api/v1/transactions/{tx_id}/")

    def restore_transaction(self, tx_id: int) -> dict:
        """2.187a: вернуть мягко удалённую операцию (идемпотентно)."""
        return self._request("POST", f"/api/v1/transactions/{tx_id}/restore/")

    def list_okx_transfer_suggestions(self) -> dict:
        return self._request("GET", "/api/v1/okx/transfers/suggestions/")

    def link_okx_transfer(self, okx_transaction: int, candidate: int, amount: float | None = None) -> dict:
        payload = {"okx_transaction": okx_transaction, "candidate": candidate}
        if amount is not None:
            payload["amount"] = amount
        return self._request("POST", "/api/v1/okx/transfers/link/", json=payload)

    def undo_okx_transfer(self, token: str) -> dict:
        """Отменить последнее связывание по подписанному токену (2.143b)."""
        return self._request("POST", "/api/v1/okx/transfers/undo/", json={"token": token})

    def list_planned_transactions(self, **params) -> list:
        return self._request("GET", "/api/v1/interactions/planned-transactions/", params=params)

    def list_budgets(self, **params) -> list:
        return self._request("GET", "/api/v1/interactions/budgets/", params=params)

    def get_prices(self, symbols: list[str] | None = None) -> list:
        params = {"symbols": ",".join(symbols)} if symbols else {}
        return self._request("GET", "/api/v1/prices/", params=params, auth=False)

    def get_fx_rates(self, base: str = "USD") -> list:
        """Курсы фиатных валют (2.50): строка — 1 ``quote`` = ``rate`` ``base`` (публично)."""
        return self._request("GET", "/api/v1/fx-rates/", params={"base": base}, auth=False)

    def list_categories(self, **params) -> list:
        return self._request("GET", "/api/v1/categories/", params=params)

    def create_category(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/categories/", json=payload)

    def update_category(self, category_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/api/v1/categories/{category_id}/", json=payload)

    def delete_category(self, category_id: int) -> None:
        self._request("DELETE", f"/api/v1/categories/{category_id}/")

    def list_envelopes(self, **params) -> list:
        return self._request("GET", "/api/v1/envelopes/", params=params)

    def create_envelope(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/envelopes/", json=payload)

    def update_envelope(self, envelope_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/api/v1/envelopes/{envelope_id}/", json=payload)

    def delete_envelope(self, envelope_id: int) -> None:
        self._request("DELETE", f"/api/v1/envelopes/{envelope_id}/")

    def list_goals(self, **params) -> list:
        return self._request("GET", "/api/v1/goals/", params=params)

    def create_goal(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/goals/", json=payload)

    def update_goal(self, goal_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/api/v1/goals/{goal_id}/", json=payload)

    def delete_goal(self, goal_id: int) -> None:
        self._request("DELETE", f"/api/v1/goals/{goal_id}/")

    def list_budget_templates(self, **params) -> list:
        return self._request("GET", "/api/v1/budget-templates/", params=params)

    def create_budget_template(self, payload: dict) -> dict:
        return self._request("POST", "/api/v1/budget-templates/", json=payload)

    def update_budget_template(self, template_id: int, payload: dict) -> dict:
        return self._request("PATCH", f"/api/v1/budget-templates/{template_id}/", json=payload)

    def delete_budget_template(self, template_id: int) -> None:
        self._request("DELETE", f"/api/v1/budget-templates/{template_id}/")

    def apply_budget_template(self, template_id: int) -> dict:
        return self._request("POST", f"/api/v1/budget-templates/{template_id}/apply/")


__all__ = [
    "ApiError",
    "AuthenticationError",
    "BackendUnreachableError",
    "RestClient",
    "RestClientError",
]
