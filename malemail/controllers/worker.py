"""Background execution with QThread + signals/slots (NFR-03, Architecture doc 3.3).

Every network or disk task runs on its own QThread. Results travel back to
the controller (which lives on the GUI thread) through a queued signal, so
view updates always happen on the GUI thread.
"""

from __future__ import annotations

import itertools
import logging
from typing import Any, Callable, Optional

from PySide6.QtCore import QObject, QThread, Signal, Slot

from malemail.models.errors import MaleMailError

log = logging.getLogger(__name__)

_ids = itertools.count(1)


class Worker(QThread):
    done = Signal(int, bool, object)  # task id, ok, result-or-exception

    def __init__(self, task_id: int, fn: Callable[..., Any], args: tuple, kwargs: dict):
        super().__init__()
        self.task_id = task_id
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            result = self._fn(*self._args, **self._kwargs)
        except Exception as exc:  # reported to the controller, never crashes the app
            if isinstance(exc, MaleMailError):
                log.warning("%s: %s (%s)", type(exc).__name__, exc.user_message, exc.detail)
            else:
                log.exception("background task failed")
            self.done.emit(self.task_id, False, exc)
            return
        self.done.emit(self.task_id, True, result)


def friendly_message(exc: BaseException) -> str:
    if isinstance(exc, MaleMailError):
        return exc.user_message
    return "An unexpected error occurred. Please try again."


class BaseController(QObject):
    busy_changed = Signal(bool, str)  # drives loading spinners / status messages
    error = Signal(str)  # user-friendly error notice (NFR-08)

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._tasks: dict[int, tuple[Worker, Optional[Callable], Optional[Callable], bool]] = {}

    def run_task(
        self,
        fn: Callable[..., Any],
        *args: Any,
        on_success: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[BaseException], None]] = None,
        busy_message: str = "",
        **kwargs: Any,
    ) -> int:
        task_id = next(_ids)
        worker = Worker(task_id, fn, args, kwargs)
        worker.done.connect(self._on_done)
        self._tasks[task_id] = (worker, on_success, on_error, bool(busy_message))
        if busy_message:
            self.busy_changed.emit(True, busy_message)
        worker.start()
        return task_id

    @Slot(int, bool, object)
    def _on_done(self, task_id: int, ok: bool, payload: object) -> None:
        entry = self._tasks.pop(task_id, None)
        if entry is None:
            return
        worker, on_success, on_error, busy = entry
        worker.wait()
        worker.deleteLater()
        if busy:
            self.busy_changed.emit(False, "")
        if ok:
            if on_success:
                on_success(payload)
        elif on_error:
            on_error(payload)  # type: ignore[arg-type]
        else:
            self.error.emit(friendly_message(payload))  # type: ignore[arg-type]

    def has_running_tasks(self) -> bool:
        return bool(self._tasks)

    def wait_all(self, timeout_ms: int = 5000) -> None:
        for worker, *_ in list(self._tasks.values()):
            worker.wait(timeout_ms)
