"""2.187a: тост «Удалено — Отменить» после мягкого удаления операции."""

from __future__ import annotations

import asyncio

from application.api import ApiError, BackendUnreachableError

from MySpaceShared.components.toast import show_toast_action

UNDO_SECONDS = 10_000


class UndoDeleteMixin:
    """Тост «Удалено — Отменить» на 10 секунд; восстановление — в наследнике."""

    def _show_undo_toast(self, tx: dict) -> None:
        async def undo() -> None:
            try:
                await self._restore_transaction(tx)
            except (ApiError, BackendUnreachableError) as exc:
                self._show_error(f"Ошибка восстановления: {exc}")

        show_toast_action(self.page, "Удалено", "Отменить", lambda: asyncio.create_task(undo()), duration=UNDO_SECONDS)


__all__ = ["UNDO_SECONDS", "UndoDeleteMixin"]
