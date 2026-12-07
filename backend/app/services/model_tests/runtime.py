"""Model tests' per-instance state, held on ``AppContext.model_tests``."""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .estimate import PriceBook


@dataclass
class ModelTestsRuntime:
    #: Set to start the next queued job (or to stop the one running) now.
    wake: threading.Event = field(default_factory=threading.Event)
    #: Guards ``child``, ``running_id`` and ``prices``.
    lock: threading.Lock = field(default_factory=threading.Lock)
    #: The job running now, a ``python -m evals library`` process, and its id.
    child: subprocess.Popen[bytes] | None = None
    running_id: int | None = None
    #: Set while the worker shuts down: a job it cuts off was interrupted.
    stopping: threading.Event = field(default_factory=threading.Event)
    #: Catalog prices by endpoint: when they were read (monotonic) and the
    #: book, None when the read failed.
    prices: dict[str, tuple[float, PriceBook | None]] = field(default_factory=dict)
