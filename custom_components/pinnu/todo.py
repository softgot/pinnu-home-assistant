"""En att göra-lista per lapp."""

from __future__ import annotations

from collections.abc import Coroutine
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import entity_unique_id
from .checklist import Task, parse_tasks
from .const import DOMAIN
from .coordinator import PinnuCoordinator
from .protocol import AuthError, CannotConnect, Conflict, NoteGone, PinnuError, ReadOnly
from .selection import title_of
from .sync import EmptyItem, ItemChanged, UnsafeRewrite, create_item, delete_items, update_item

# En ändring i taget, så att två snabba tryck på surfplattan inte krockar med varandra.
PARALLEL_UPDATES = 1

EDITABLE = (
    TodoListEntityFeature.CREATE_TODO_ITEM
    | TodoListEntityFeature.UPDATE_TODO_ITEM
    | TodoListEntityFeature.DELETE_TODO_ITEM
)

# Felet -> nyckeln i translations/*.json, "exceptions".
ERRORS: tuple[tuple[type[PinnuError], str], ...] = (
    (AuthError, "auth"),
    (CannotConnect, "cannot_connect"),
    (ReadOnly, "read_only"),
    (NoteGone, "gone"),
    (Conflict, "conflict"),
    (ItemChanged, "changed"),
    (EmptyItem, "empty"),
    (UnsafeRewrite, "unsafe"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator: PinnuCoordinator = entry.runtime_data
    added: set[str] = set()

    @callback
    def add_new_lists() -> None:
        new = [note_id for note_id in coordinator.data if note_id not in added]
        added.update(new)
        if new:
            async_add_entities(PinnuTodoList(coordinator, note_id) for note_id in new)

    add_new_lists()
    # Lyssnaren håller också hämtningen igång när det inte finns någon lista än.
    entry.async_on_unload(coordinator.async_add_listener(add_new_lists))


def _error(key: str) -> HomeAssistantError:
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)


class PinnuTodoList(CoordinatorEntity[PinnuCoordinator], TodoListEntity):
    """Raderna i en lapp. Rubriken och raderna är bara text, vem som än har skrivit dem."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: PinnuCoordinator, note_id: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._note_id = note_id
        self._tasks: dict[str, Task] = {}
        self._attr_unique_id = entity_unique_id(entry, note_id)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id)},
            name="Pinnu",
            manufacturer="Point Mörling",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://pinnu.app",
        )
        self._read_data()

    @property
    def available(self) -> bool:
        return super().available and self._note_id in self.coordinator.data

    @callback
    def _handle_coordinator_update(self) -> None:
        self._read_data()
        super()._handle_coordinator_update()

    def _read_data(self) -> None:
        note = self.coordinator.data.get(self._note_id)
        if note is None:
            return
        tasks = parse_tasks(note.body)
        self._tasks = {task.uid: task for task in tasks}
        self._attr_name = title_of(note)
        # En lapp som bara får läsas erbjuder ingen bockning. Servern nekar den också.
        self._attr_supported_features = TodoListEntityFeature(0) if note.read_only else EDITABLE
        self._attr_todo_items = [
            TodoItem(
                uid=task.uid,
                summary=task.text,
                status=TodoItemStatus.COMPLETED if task.checked else TodoItemStatus.NEEDS_ACTION,
            )
            for task in tasks
        ]

    async def async_create_todo_item(self, item: TodoItem) -> None:
        await self._async_write(
            create_item(
                self.coordinator.client,
                self._note_id,
                item.summary or "",
                item.status == TodoItemStatus.COMPLETED,
            )
        )

    async def async_update_todo_item(self, item: TodoItem) -> None:
        ref = self._tasks.get(item.uid or "")
        if ref is None:
            raise _error("changed")
        checked = ref.checked if item.status is None else item.status == TodoItemStatus.COMPLETED
        await self._async_write(update_item(self.coordinator.client, self._note_id, ref, item.summary, checked))

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        refs = [self._tasks[uid] for uid in uids if uid in self._tasks]
        await self._async_write(delete_items(self.coordinator.client, self._note_id, refs))

    async def _async_write(self, change: Coroutine[Any, Any, None]) -> None:
        try:
            await change
        except PinnuError as err:
            if isinstance(err, AuthError):
                self.coordinator.config_entry.async_start_reauth(self.hass)
            raise _error(next((key for kind, key in ERRORS if isinstance(err, kind)), "failed")) from err
        finally:
            # Visa det som står i Pinnu nu, också när ändringen inte gick: surfplattan får inte
            # stå kvar med ett kryss som aldrig sparades.
            await self.coordinator.async_refresh()
            self.async_write_ha_state()
