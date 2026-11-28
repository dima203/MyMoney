import asyncio
import datetime
from collections import defaultdict
from itertools import starmap
from pathlib import Path

import flet as ft
from application.api import ApiError, BackendUnreachableError
from application.components import BaseView
from application.components.csv_import_dialog import CsvImportDialog
from application.components.file_save import export_csv, file_picker, show_toast
from application.components.navigation_items import NAVIGATION_ITEMS
from application.components.recurrence_fields import RecurrenceEditor
from application.components.transaction_card import TransactionCard
from application.display import (
    FAB_CLEARANCE,
    account_currency,
    account_display_name,
    is_read_only_transaction,
    transaction_badge,
)
from application.session_cache import CACHE, TRANSACTIONS, invalidate_data
from application.transaction_form import form_state
from application.view.amount_currency import AmountCurrencyMixin
from application.view.category_actions import CategoryActionsMixin
from application.view.dialogs import dialog_width, full_width, half_width
from application.view.stale_cache import build_stale_banner, payload_changed
from application.view.undo_delete import UNDO_SECONDS, UndoDeleteMixin
from core.category_suggest import suggest_category
from core.csv_export import transactions_csv
from core.csv_import import Statement, parse_csv
from core.transaction_filters import (
    ALL_CATEGORY,
    PERIOD_OPTIONS,
    SOURCE_OPTIONS,
    TYPE_OPTIONS,
    filter_transactions,
    has_active_filters,
)

from MySpaceShared.components.confirm_dialog import ConfirmDialog
from MySpaceShared.components.connection_status import ConnectionBanner
from MySpaceShared.components.empty_state import EmptyState
from MySpaceShared.components.form_kit import MoneyField, parse_money
from MySpaceShared.components.loading_state import LoadingState
from MySpaceShared.core.formatting import format_date

DAY_HEADER_HEIGHT = 36
SCROLL_EPSILON = 0.5


def is_native_amount(value) -> bool:
    if value is None:
        return True
    try:
        return abs(float(value) - 1.0) < 1e-9
    except (TypeError, ValueError):
        return True


def resolve_row_currency(entries: list[dict], account_map: dict) -> str:
    """Валюта строки: общий unit «родных» записей; пусто при смешанных переводах."""
    native_units: set[str] = set()
    all_units: set[str] = set()
    for entry in entries:
        unit = str(account_map.get(entry.get("account"), {}).get("resource") or "").strip()
        if not unit:
            continue
        all_units.add(unit)
        if is_native_amount(entry.get("unit_price")):
            native_units.add(unit)
    if len(native_units) == 1:
        return next(iter(native_units))
    if not native_units and len(all_units) == 1:
        return next(iter(all_units))
    return ""


def day_group_offsets(
    content_height: float,
    card_counts: list[int],
    spacing: int = 8,
    header_height: int = DAY_HEADER_HEIGHT,
    trailer_height: int = FAB_CLEARANCE,
) -> list[float] | None:
    """Y-координаты шапок групп в контенте списка; None, если геометрия непригодна."""
    n_groups = len(card_counts)
    n_cards = sum(card_counts)
    if n_groups == 0 or n_cards == 0:
        return []
    usable = content_height - n_groups * header_height - (n_cards + n_groups) * spacing - trailer_height
    card_height = usable / n_cards
    if card_height <= 0:
        return None
    offsets: list[float] = []
    y = 0.0
    for count in card_counts:
        offsets.append(y)
        y += header_height + spacing + count * (card_height + spacing)
    return offsets


def day_group_index(offsets: list[float], pixels: float) -> int:
    """Индекс верхней видимой группы: самая большая шапка, не ниже точки фиксации."""
    index = 0
    for i, offset in enumerate(offsets):
        if offset <= pixels + SCROLL_EPSILON:
            index = i
        else:
            break
    return index


class TransactionsView(AmountCurrencyMixin, CategoryActionsMixin, UndoDeleteMixin, BaseView):
    def __init__(self, route: str, api_client, transaction_view=None, account_view=None, connection_banner=None):
        self.api_client = api_client
        self._transaction_view = transaction_view
        self._account_view = account_view
        self._connection_banner = connection_banner or ConnectionBanner()
        self._disposed = False
        self._transactions: list[dict] = []
        self._accounts: list[dict] = []
        self._account_map: dict[int, dict] = {}
        self._categories: list[str] = []
        self._category_rows: list[dict] = []
        self._day_groups: list[tuple[str, int]] = []

        self._error_text = ft.Text("", size=13, color=ft.Colors.ERROR, visible=False)
        self._loading = LoadingState()
        self._loading.visible = True
        self._stale_banner = build_stale_banner(self._retry_load)
        self._pinned_label = ft.Text("", size=13, weight=ft.FontWeight.W_600, color=ft.Colors.ON_SURFACE_VARIANT)
        self._pinned_header = ft.Container(
            content=self._pinned_label,
            height=DAY_HEADER_HEIGHT,
            left=0,
            right=0,
            top=0,
            padding=ft.Padding.symmetric(horizontal=16),
            alignment=ft.Alignment.CENTER_LEFT,
            bgcolor=ft.Colors.SURFACE,
            visible=False,
            ignore_interactions=True,
        )
        self._tx_list = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO, expand=True, on_scroll=self._on_tx_scroll)

        self._filter_category = ft.Dropdown(
            label="Категория",
            options=[ft.dropdown.Option("Все")],
            value="Все",
            border=ft.OutlineInputBorder(border_radius=8),
            width=160,
            on_select=self._apply_filters,
        )
        self._show_snapshots = ft.Switch(
            label="Снапшоты",
            value=False,
            tooltip="Показывать технические записи синхронизации (OKX)",
            on_change=self._apply_filters,
        )
        self._filter_period = ft.Dropdown(
            label="Период",
            options=list(starmap(ft.dropdown.Option, PERIOD_OPTIONS)),
            value="all",
            border=ft.OutlineInputBorder(border_radius=8),
            on_select=self._apply_filters,
        )
        self._filter_account = ft.Dropdown(
            label="Счёт",
            options=[ft.dropdown.Option("all", text="Все счета")],
            value="all",
            border=ft.OutlineInputBorder(border_radius=8),
            on_select=self._apply_filters,
        )
        self._filter_type = ft.Dropdown(
            label="Тип",
            options=list(starmap(ft.dropdown.Option, TYPE_OPTIONS)),
            value="all",
            border=ft.OutlineInputBorder(border_radius=8),
            on_select=self._apply_filters,
        )
        self._filter_source = ft.Dropdown(
            label="Источник",
            options=list(starmap(ft.dropdown.Option, SOURCE_OPTIONS)),
            value="all",
            border=ft.OutlineInputBorder(border_radius=8),
            on_select=self._apply_filters,
        )
        for field in (
            self._filter_period,
            self._filter_account,
            self._filter_type,
            self._filter_category,
            self._filter_source,
        ):
            field.col = {"xs": 12, "sm": 6, "md": 3}
        self._filters_row = ft.ResponsiveRow(
            controls=[
                self._filter_period,
                self._filter_account,
                self._filter_type,
                self._filter_category,
                self._filter_source,
                self._show_snapshots,
            ],
            spacing=8,
            run_spacing=8,
            columns=12,
        )
        self._reset_filters_button = ft.TextButton(
            "Сбросить фильтры",
            visible=False,
            on_click=self._reset_filters,
        )
        self._filter_bar = ft.Row(
            controls=[
                self._reset_filters_button,
                ft.Container(expand=True),
                ft.IconButton(
                    ft.Icons.DOWNLOAD_OUTLINED,
                    tooltip="Экспорт CSV",
                    on_click=self._export_csv,
                ),
                ft.IconButton(
                    ft.Icons.UPLOAD_FILE_OUTLINED,
                    tooltip="Импорт CSV",
                    on_click=self._import_csv,
                ),
            ],
            alignment=ft.MainAxisAlignment.START,
        )

        content = ft.Column(
            controls=[
                self._connection_banner,
                self._error_text,
                self._stale_banner,
                self._loading,
                self._filters_row,
                self._filter_bar,
                ft.Stack(controls=[self._tx_list, self._pinned_header], expand=True),
            ],
            expand=True,
        )

        super().__init__(
            content=content, title="Транзакции", route=route, selected_index=1, navigation_items=NAVIGATION_ITEMS
        )
        self.floating_action_button = ft.FloatingActionButton(
            icon=ft.Icons.ADD,
            on_click=self._show_add_dialog,
            bgcolor=ft.Colors.PRIMARY,
            foreground_color=ft.Colors.ON_PRIMARY,
        )

    def did_mount(self):
        super().did_mount()
        self._load_task = asyncio.create_task(self._load_data())

    def dispose(self):
        self._disposed = True

    def _retry_load(self) -> None:
        invalidate_data(TRANSACTIONS)
        self._load_task = asyncio.create_task(self._load_data())

    def _transactions_snapshot(self) -> dict:
        return {"transactions": self._transactions, "accounts": self._accounts}

    def _paint_transactions(self, snapshot: dict) -> None:
        self._transactions = list(snapshot.get("transactions") or [])
        self._accounts = list(snapshot.get("accounts") or [])
        self._account_map = {a["id"]: a for a in self._accounts}
        self._collect_categories()
        self._loading.visible = False
        self._stale_banner.visible = False
        self._rebuild_list()

    async def _load_data(self):
        cached = CACHE.get(TRANSACTIONS)
        if cached:
            self._paint_transactions(cached)
            self.update()
        else:
            self._error_text.visible = False
            self._loading.visible = True
            self._tx_list.controls.clear()
            self.update()
        try:
            if self._transaction_view and self._account_view:
                transactions = await asyncio.to_thread(self._transaction_view.get_all)
                accounts = await asyncio.to_thread(self._account_view.get_all)
            else:
                transactions, accounts = await asyncio.gather(
                    asyncio.to_thread(self.api_client.list_transactions),
                    asyncio.to_thread(self.api_client.list_accounts),
                )
            if self._disposed:
                return

            self._error_text.visible = False
            self._stale_banner.visible = False
            self._transactions = transactions if isinstance(transactions, list) else transactions.get("results", [])
            self._accounts = accounts if isinstance(accounts, list) else accounts.get("results", [])
            self._account_map = {a["id"]: a for a in self._accounts}
            self._collect_categories()

            self._loading.visible = False
            if self._transaction_view and not self._transaction_view.is_online:
                self._connection_banner.show()
            else:
                self._connection_banner.hide()
            await self._load_sections()
            if self._disposed:
                return
            snapshot = self._transactions_snapshot()
            CACHE.set(TRANSACTIONS, snapshot)
            if not cached or payload_changed(cached, snapshot):
                self._rebuild_list()
            self.update()
        except BackendUnreachableError:
            self._fail_load("Сервер недоступен", cached)
        except ApiError as exc:
            self._fail_load(f"Ошибка загрузки: {exc}", cached)

    def _fail_load(self, message: str, cached) -> None:
        """Ошибка сети: с кэшем — данные и баннер «могли устареть», без кэша — текст ошибки."""
        if self._disposed:
            return
        self._loading.visible = False
        if cached:
            self._stale_banner.visible = True
            self.update()
            return
        self._show_error(message)

    async def _load_sections(self) -> None:
        """Словарь категорий (2.53) и данные наследников после основных списков."""
        await self._load_categories()

    async def _delete_transaction(self, tx: dict) -> None:
        """Удалить операцию через офлайн-слой, если он есть, иначе напрямую API."""
        if self._transaction_view:
            await asyncio.to_thread(self._transaction_view.delete, tx["id"])
        else:
            await asyncio.to_thread(self.api_client.delete_transaction, tx["id"])

    async def _restore_transaction(self, tx: dict) -> None:
        """2.187a: вернуть мягко удалённую операцию и обновить список."""
        if self._transaction_view:
            await asyncio.to_thread(self._transaction_view.restore, tx["id"])
        else:
            await asyncio.to_thread(self.api_client.restore_transaction, tx["id"])
        invalidate_data()
        await self._load_data()

    def _collect_categories(self):
        cats = set()
        for tx in self._transactions:
            cat = tx.get("category", "")
            if cat:
                cats.add(cat)
        self._categories = sorted(cats)
        options = [ft.dropdown.Option(ALL_CATEGORY)] + [ft.dropdown.Option(c) for c in self._categories]
        self._filter_category.options = options
        account_options = [ft.dropdown.Option("all", text="Все счета")]
        account_options += [
            ft.dropdown.Option(str(account["id"]), text=account_display_name(account)) for account in self._accounts
        ]
        self._filter_account.options = account_options

    def _apply_filters(self, e=None):
        self._reset_filters_button.visible = self._has_active_filters()
        self._rebuild_list()

    def _show_error(self, message: str) -> None:
        self._error_text.value = message
        self._error_text.visible = True
        self.update()

    async def _export_csv(self, _event=None) -> None:
        """Сохранить видимые операции (все фильтры ленты, скрытые снимки, порядок по дате) в CSV-файл."""
        await export_csv(
            self.page,
            kind="transactions",
            content=transactions_csv(self._get_filtered_transactions(), self._accounts),
            on_error=self._show_error,
        )

    async def _import_csv(self, _event=None) -> None:
        """Выбрать CSV-выписку и открыть предпросмотр импорта."""
        path = await self._pick_csv_path()
        if path is None:
            return
        if not path:
            self._show_error("Не удалось прочитать выписку")
            return
        statement = await self._read_statement(path)
        if statement is not None:
            CsvImportDialog(statement=statement, accounts=self._accounts, on_import=self._apply_import).show(self.page)

    async def _pick_csv_path(self) -> str | None:
        """Путь выбранного CSV-файла: None — диалог отменён, пустая строка — путь недоступен."""
        with file_picker(self.page) as picker:
            files = await picker.pick_files(
                dialog_title="Выберите CSV-выписку",
                allowed_extensions=["csv"],
                file_type=ft.FilePickerFileType.CUSTOM,
            )
        return (files[0].path or "") if files else None

    async def _read_statement(self, path: str) -> Statement | None:
        """Разобрать выписку; None — ошибка уже показана в панели."""
        try:
            text = await asyncio.to_thread(Path(path).read_text, encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            self._show_error(f"Ошибка чтения файла: {exc}")
            return None
        statement = parse_csv(text)
        if not statement.rows:
            self._show_error("В выписке нет строк для импорта")
            return None
        return statement

    async def _apply_import(self, payloads: list[dict]) -> None:
        """Записать операции пачкой (через офлайн-слой, если он есть)."""
        add = self._transaction_adder()
        for payload in payloads:
            await asyncio.to_thread(add, payload)
        show_toast(self.page, f"Импортировано операций: {len(payloads)}")
        invalidate_data()
        await self._load_data()

    def _transaction_adder(self):
        """Функция записи операции: офлайн-слой, если он есть, иначе прямой API."""
        return self._transaction_view.add if self._transaction_view else self.api_client.create_transaction

    def _filter_kwargs(self) -> dict:
        """Текущие значения фильтров в виде kwargs для filter_transactions/has_active_filters."""
        return {
            "period": self._filter_period.value or "all",
            "account_id": self._filter_account.value,
            "tx_type": self._filter_type.value or "all",
            "category": self._filter_category.value or ALL_CATEGORY,
            "source": self._filter_source.value or "all",
        }

    def _get_filtered_transactions(self) -> list[dict]:
        filtered = self._transactions
        if not self._show_snapshots.value:
            filtered = [tx for tx in filtered if not is_read_only_transaction(tx)]
        filtered = filter_transactions(filtered, **self._filter_kwargs())
        filtered.sort(key=lambda tx: tx.get("date", ""), reverse=True)
        return filtered

    def _has_active_filters(self) -> bool:
        return has_active_filters(**self._filter_kwargs())

    def _reset_filters(self, _event=None) -> None:
        """Вернуть все фильтры к «Все» (2.188)."""
        self._filter_period.value = "all"
        self._filter_account.value = "all"
        self._filter_type.value = "all"
        self._filter_category.value = ALL_CATEGORY
        self._filter_source.value = "all"
        self._apply_filters()

    def _rebuild_list(self):
        self._tx_list.controls.clear()
        self._day_groups = []
        self._pinned_label.value = ""
        self._pinned_header.visible = False
        filtered = self._get_filtered_transactions()

        if not filtered:
            active = self._has_active_filters()
            self._tx_list.controls.append(
                EmptyState(
                    icon=ft.Icons.RECEIPT_LONG,
                    title="Ничего не найдено" if active else "Нет транзакций",
                    subtitle="Измените фильтры или добавьте операцию" if active else "Нажмите + чтобы добавить",
                )
            )
            self.update()
            return

        grouped = self._group_by_date(filtered)
        self._day_groups = [(date_label, len(txs)) for date_label, txs in grouped.items()]
        for date_label, txs in grouped.items():
            header = ft.Container(
                content=ft.Text(date_label, size=13, weight=ft.FontWeight.W_600, color=ft.Colors.ON_SURFACE_VARIANT),
                height=DAY_HEADER_HEIGHT,
                padding=ft.Padding.symmetric(horizontal=16),
                alignment=ft.Alignment.CENTER_LEFT,
            )
            self._tx_list.controls.append(header)

            for tx in txs:
                card = self._build_card(tx)
                self._tx_list.controls.append(card)

        self._tx_list.controls.append(ft.Container(height=FAB_CLEARANCE))
        self.update()

    def _group_by_date(self, transactions: list[dict]) -> dict[str, list[dict]]:
        groups: dict[str, list[dict]] = defaultdict(list)
        today = datetime.date.today()
        yesterday = today - datetime.timedelta(days=1)

        for tx in transactions:
            date_str = tx.get("date", "")
            try:
                dt = datetime.datetime.fromisoformat(date_str)
                d = dt.date()
            except (ValueError, TypeError):
                d = today

            if d == today:
                label = "Сегодня"
            elif d == yesterday:
                label = "Вчера"
            else:
                label = format_date(d)
            groups[label].append(tx)

        return dict(groups)

    def _resolve_currency(self, entries: list[dict]) -> str:
        return resolve_row_currency(entries, self._account_map)

    def _on_tx_scroll(self, e):
        show = False
        label = ""
        if self._day_groups and e.max_scroll_extent > SCROLL_EPSILON:
            offsets = day_group_offsets(e.extent_total, [count for _, count in self._day_groups])
            if offsets and e.pixels > SCROLL_EPSILON:
                label = self._day_groups[day_group_index(offsets, e.pixels)][0]
                show = True
        if show:
            changed = not self._pinned_header.visible or self._pinned_label.value != label
            self._pinned_label.value = label
            self._pinned_header.visible = True
            if changed:
                self.update()
        elif self._pinned_header.visible:
            self._pinned_header.visible = False
            self.update()

    def _build_card(self, tx: dict) -> TransactionCard:
        entries = tx.get("entries", [])
        total = sum(float(e.get("amount", 0)) for e in entries)
        first_entry = entries[0] if entries else {}
        account_id = first_entry.get("account")
        account = self._account_map.get(account_id, {})
        account_name = account_display_name(account)
        currency = self._resolve_currency(entries)

        try:
            timestamp = datetime.datetime.fromisoformat(tx.get("date", ""))
        except (ValueError, TypeError):
            timestamp = None

        options = self._transfer_card_options(tx)
        badge = options.pop("badge", transaction_badge(tx))
        return TransactionCard(
            description=tx.get("description", ""),
            amount=total,
            account_name=account_name,
            currency=currency,
            category=tx.get("category", ""),
            timestamp=timestamp,
            on_edit=lambda t=tx: self._show_edit_dialog(t),
            on_delete=lambda t=tx: self._show_delete_confirm(t),
            read_only=is_read_only_transaction(tx) or bool(tx.get("read_only")),
            badge=badge,
            on_category=(lambda t=tx: self._show_category_dialog(t))
            if tx.get("read_only") and not is_read_only_transaction(tx)
            else None,
            **options,
        )

    def _transfer_card_options(self, tx: dict) -> dict:
        """Доп. бейдж/действие карточки (2.160b переопределяет для OKX-переводов)."""
        return {}

    def _show_category_dialog(self, tx: dict) -> None:
        """Read-only OKX-операция: единственное разрешённое действие — категория."""

        async def save(_event) -> None:
            category = (picker.value or "").strip()
            updater = self._transaction_view.update if self._transaction_view else self.api_client.update_transaction
            try:
                await asyncio.to_thread(updater, tx["id"], {"category": category})
            except (ApiError, BackendUnreachableError, AttributeError) as exc:
                self._show_error(f"Не удалось сохранить категорию: {exc}")
                return
            self.page.pop_dialog()
            invalidate_data()
            await self._load_data()

        picker = self._build_category_picker(tx.get("category", ""))
        dialog = ft.AlertDialog(
            title=ft.Text("Категория"),
            content=ft.Container(content=picker, width=320),
            actions=[
                ft.TextButton("Отмена", on_click=lambda _: self.page.pop_dialog()),
                ft.Button("Сохранить", on_click=lambda e: asyncio.create_task(save(e))),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    def _show_add_dialog(self, e):
        self._open_transaction_dialog()

    def _show_edit_dialog(self, tx: dict):
        self._open_transaction_dialog(tx=tx)

    def _open_transaction_dialog(self, tx: dict | None = None, planned: bool = False):
        is_edit = tx is not None
        if planned:
            title = "Редактировать план" if is_edit else "Новый план"
        else:
            title = "Редактировать транзакцию" if is_edit else "Новая транзакция"

        type_options = [
            ft.Radio(value="expense", label="Расход"),
            ft.Radio(value="income", label="Доход"),
        ]
        if not planned:
            type_options.append(ft.Radio(value="transfer", label="Перевод"))
        type_group = ft.RadioGroup(
            content=ft.Row(type_options, spacing=16),
            value="expense",
        )

        account_options = [ft.dropdown.Option(key=str(a["id"]), text=account_display_name(a)) for a in self._accounts]
        account_dropdown = ft.Dropdown(
            label="Счёт", options=account_options, border=ft.OutlineInputBorder(border_radius=8)
        )

        to_account_dropdown = ft.Dropdown(
            label="Счёт получения",
            options=account_options,
            border=ft.OutlineInputBorder(border_radius=8),
            visible=False,
        )

        amount_field = MoneyField(
            label="Сумма",
            currency="",
            border=ft.OutlineInputBorder(border_radius=8),
        )
        description_field = ft.TextField(label="Описание", border=ft.OutlineInputBorder(border_radius=8))

        account_dropdown.on_change = lambda event: self._sync_amount_currency(amount_field, event.control.value)

        def on_description_change(_event):
            if category_picker.value:
                return
            allowed = self._active_category_names() if self._category_rows else None
            guess = suggest_category(description_field.value, self._transactions, allowed)
            if guess:
                category_picker.value = guess

        category_picker = self._build_category_picker(tx.get("category", "") if is_edit else "")
        self._category_picker = category_picker
        description_field.on_change = on_description_change

        now = datetime.datetime.now()
        if is_edit:
            try:
                now = datetime.datetime.fromisoformat(tx.get("date", now.isoformat()))
            except (ValueError, TypeError):
                now = datetime.datetime.now()

        date_field = ft.TextField(
            label="Плановая дата" if planned else "Дата",
            value=now.strftime("%Y-%m-%d"),
            border=ft.OutlineInputBorder(border_radius=8),
            read_only=True,
            suffix=ft.IconButton(
                icon=ft.Icons.CALENDAR_MONTH,
                icon_size=20,
                on_click=lambda _: self._open_date_picker(date_field),
            ),
        )

        recurrence_editor = RecurrenceEditor(tx.get("recurrence_rule", "") if is_edit and planned else "")

        error_text = ft.Text("", size=12, color=ft.Colors.ERROR, visible=False)

        def on_type_change(e):
            is_transfer = type_group.value == "transfer"
            to_account_dropdown.visible = is_transfer
            to_account_dropdown.update()

        type_group.on_change = on_type_change

        if is_edit:
            entries = tx.get("entries", [])
            if entries:
                state = form_state(entries)
                amount_field.value = state.amount_text
                account_dropdown.value = state.account_id
                amount_field.set_currency(account_currency(self._accounts, state.account_id))
                type_group.value = state.tx_type
                if state.to_account_id is not None:
                    to_account_dropdown.visible = True
                    to_account_dropdown.value = state.to_account_id
            description_field.value = tx.get("description", "")

        async def on_submit(e):
            amount_str = amount_field.value.strip() if amount_field.value else ""
            account_id_str = account_dropdown.value
            tx_type = type_group.value
            description = description_field.value.strip() if description_field.value else ""
            category = category_picker.value

            if not amount_str:
                error_text.value = "Введите сумму"
                error_text.visible = True
                self.page.update()
                return
            if not account_id_str:
                error_text.value = "Выберите счёт"
                error_text.visible = True
                self.page.update()
                return

            amount = parse_money(amount_str)
            if amount is None:
                error_text.value = "Некорректная сумма"
                error_text.visible = True
                self.page.update()
                return

            if tx_type == "expense":
                quantity = -amount
            elif tx_type == "income":
                quantity = amount
            else:
                quantity = -amount

            entries = [{"account": int(account_id_str), "quantity": quantity, "amount": quantity, "unit_price": 1}]

            if tx_type == "transfer":
                to_id = to_account_dropdown.value
                if not to_id:
                    error_text.value = "Выберите счёт получения"
                    error_text.visible = True
                    self.page.update()
                    return
                entries.append({"account": int(to_id), "quantity": amount, "amount": amount, "unit_price": 1})

            date_str = date_field.value or now.strftime("%Y-%m-%d")
            try:
                date_val = datetime.datetime.fromisoformat(date_str)
            except ValueError:
                date_val = now
            if is_edit:
                date_val = date_val.replace(
                    hour=now.hour, minute=now.minute, second=now.second, microsecond=now.microsecond
                )

            payload = {
                "date": date_val.isoformat(),
                "entries": entries,
                "category": category,
                "description": description,
                "is_planned": planned,
                "recurrence_rule": self._recurrence_payload(recurrence_editor, planned, tx, is_edit),
            }

            save_button.disabled = True
            save_button.content = "Сохранение..."
            self.page.update()

            try:
                if is_edit:
                    if self._transaction_view:
                        await asyncio.to_thread(self._transaction_view.update, tx["id"], payload)
                    else:
                        await asyncio.to_thread(self.api_client.update_transaction, tx["id"], payload)
                else:
                    await asyncio.to_thread(self._transaction_adder(), payload)

                self.page.pop_dialog()
                invalidate_data()
                await self._load_data()
            except (ApiError, BackendUnreachableError) as exc:
                save_button.disabled = False
                save_button.content = "Сохранить"
                error_text.value = str(exc)
                error_text.visible = True
                self.page.update()

        save_button = ft.Button("Сохранить", on_click=on_submit)

        form_controls = [
            *full_width(type_group),
            *half_width(account_dropdown),
            *half_width(to_account_dropdown),
            *half_width(amount_field),
            *full_width(description_field),
            *full_width(category_picker),
            *half_width(date_field),
        ]
        if planned:
            form_controls.extend(full_width(recurrence_editor))
        form_controls.extend(full_width(error_text))

        dialog = ft.AlertDialog(
            title=ft.Text(title),
            content=ft.Container(
                content=ft.ResponsiveRow(
                    form_controls,
                    spacing=12,
                    run_spacing=12,
                    columns=12,
                    width=dialog_width(self),
                ),
            ),
            actions=[
                ft.TextButton("Отмена", on_click=lambda _: self.page.pop_dialog()),
                save_button,
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.show_dialog(dialog)

    @staticmethod
    def _recurrence_payload(editor, planned: bool, tx: dict | None, is_edit: bool) -> str:
        """Правило из редактора для плана; у фактической операции правило сохраняется при правке."""
        if planned:
            return editor.value
        return (tx or {}).get("recurrence_rule", "") if is_edit else ""

    def _open_date_picker(self, date_field):
        picker = ft.DatePicker(
            on_change=lambda e: self._on_date_picked(e, date_field),
        )
        self.page.show_dialog(picker)

    def _on_date_picked(self, e, date_field):
        if e.control.value:
            date_field.value = e.control.value.strftime("%Y-%m-%d")
            date_field.update()

    def _show_delete_confirm(self, tx: dict):
        async def delete(e):
            e.control.disabled = True
            e.control.content = "Удаление..."
            self.page.update()

            try:
                await self._delete_transaction(tx)
                self.page.pop_dialog()
                invalidate_data()
                await self._load_data()
                self._show_undo_toast(tx)
            except (ApiError, BackendUnreachableError) as exc:
                e.control.disabled = False
                e.control.content = "Удалить"
                self.page.pop_dialog()
                self._show_error(f"Ошибка удаления: {exc}")

        desc = tx.get("description", "") or "Без описания"
        ConfirmDialog(
            title="Удалить транзакцию?",
            message=f'Удалить "{desc}"? Это действие можно отменить в течение {UNDO_SECONDS // 1000} секунд.',
            on_confirm=lambda e: asyncio.create_task(delete(e)),
        ).show(self.page)
