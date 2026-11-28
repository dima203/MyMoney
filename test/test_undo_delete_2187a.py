"""2.187a: тост «Удалено — Отменить» после удаления операции и восстановление."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from application.view import planned_view as planned_module
from application.view import transactions_view as module
from application.view import undo_delete
from application.view.transactions_view import TransactionsView

TX = {"id": 7, "description": "Покупка BTC", "date": "2026-08-01T12:00:00Z", "entries": []}


def _view(*, with_offline=True) -> TransactionsView:
    transaction_view = MagicMock()
    transaction_view.is_online = True
    transaction_view.get_all.return_value = []
    account_view = MagicMock()
    account_view.is_online = True
    account_view.get_all.return_value = []
    view = TransactionsView(
        route="/transactions",
        api_client=MagicMock(),
        transaction_view=transaction_view if with_offline else None,
        account_view=account_view,
    )
    view.update = MagicMock()
    return view


def _page(monkeypatch, view) -> MagicMock:
    page = MagicMock()
    monkeypatch.setattr(type(view), "page", property(lambda _self: page), raising=False)
    return page


def _capture_toast(monkeypatch, sink: dict) -> None:
    monkeypatch.setattr(
        undo_delete,
        "show_toast_action",
        lambda page, message, label, on_action, duration=8000: sink.update(
            {"message": message, "label": label, "action": on_action, "duration": duration}
        ),
    )


class TestTransactionsUndo:
    def test_undo_toast_lives_ten_seconds(self, monkeypatch):
        view = _view()
        _page(monkeypatch, view)
        sink: dict = {}
        _capture_toast(monkeypatch, sink)

        view._show_undo_toast(TX)

        assert sink["message"] == "Удалено"
        assert sink["label"] == "Отменить"
        assert sink["duration"] == 10_000
        assert callable(sink["action"])

    def test_restore_returns_record_and_reloads(self, monkeypatch):
        view = _view()
        view._load_data = AsyncMock()
        monkeypatch.setattr(module, "invalidate_data", lambda: None)

        asyncio.run(view._restore_transaction(TX))

        view._transaction_view.restore.assert_called_once_with(7)
        view._load_data.assert_awaited_once()

    def test_restore_without_offline_layer_uses_api(self, monkeypatch):
        view = _view(with_offline=False)
        view._load_data = AsyncMock()
        monkeypatch.setattr(module, "invalidate_data", lambda: None)

        asyncio.run(view._restore_transaction(TX))

        view.api_client.restore_transaction.assert_called_once_with(7)

    def test_delete_confirm_mentions_undo_and_shows_toast(self, monkeypatch):
        view = _view()
        page = _page(monkeypatch, view)
        view._load_data = AsyncMock()
        monkeypatch.setattr(module, "invalidate_data", lambda: None)
        captured: dict = {}
        monkeypatch.setattr(
            module,
            "ConfirmDialog",
            lambda **kwargs: SimpleNamespace(show=lambda _page: captured.update(kwargs)),
        )
        sink: dict = {}
        _capture_toast(monkeypatch, sink)

        view._show_delete_confirm(TX)
        assert "отменить" in captured["message"].lower()

        event = MagicMock()

        async def confirm() -> None:
            await captured["on_confirm"](event)

        asyncio.run(confirm())

        view._transaction_view.delete.assert_called_once_with(7)
        page.pop_dialog.assert_called_once()
        assert sink["message"] == "Удалено"


class TestPlannedUndo:
    def test_planned_delete_also_offers_undo(self, monkeypatch):
        view = planned_module.PlannedView(
            route="/planned",
            api_client=MagicMock(),
            transaction_view=MagicMock(is_online=True, get_all=MagicMock(return_value=[])),
            account_view=MagicMock(get_all=MagicMock(return_value=[])),
        )
        view.update = MagicMock()
        view._load_data = AsyncMock()
        page = MagicMock()
        monkeypatch.setattr(type(view), "page", property(lambda _self: page), raising=False)
        captured: dict = {}
        monkeypatch.setattr(
            planned_module,
            "ConfirmDialog",
            lambda **kwargs: SimpleNamespace(show=lambda _page: captured.update(kwargs)),
        )
        sink: dict = {}
        _capture_toast(monkeypatch, sink)

        view._show_delete_confirm(TX)

        async def confirm() -> None:
            await captured["on_confirm"](MagicMock())

        asyncio.run(confirm())

        assert sink["message"] == "Удалено"
        assert sink["duration"] == 10_000
