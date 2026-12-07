import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from core.contracts import IssueScope

log = logging.getLogger(__name__)


class InvestigationMemory(Protocol):
    def get(self, run_id: str) -> dict | None: ...
    def queue(self, scope: IssueScope, owner_id: str, parent_id: str | None = None) -> dict | None: ...
    def recover(self) -> list[str]: ...
    def claim(self, run_id: str) -> IssueScope | None: ...
    def append(self, run_id: str, step: dict) -> None: ...
    def finish(self, run_id: str, result: dict) -> None: ...
    def fail(self, run_id: str) -> None: ...


class InvestigationService:
    def __init__(self, memory: InvestigationMemory, mapper: Callable[..., dict], *, with_owner: bool = False):
        self.memory = memory
        self.mapper = mapper
        self.with_owner = with_owner
        self.workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix='owe-trace')

    def resume(self):
        for run_id in self.memory.recover():
            self.workers.submit(self.run, run_id)

    def close(self):
        self.workers.shutdown(wait=True)

    def schedule(self, scope: IssueScope, owner_id: str, parent_id: str | None = None) -> dict | None:
        run = self.memory.queue(scope, owner_id, parent_id)
        if run:
            self.workers.submit(self.run, run['id'])
        return run

    def run(self, run_id: str):
        try:
            scope = self.memory.claim(run_id)
            if scope is None:
                return
            def progress(step):
                self.memory.append(run_id, step)

            owner = (self.memory.get(run_id) or {}).get('owner_id') if self.with_owner else None
            result = self.mapper(scope, progress, owner) if self.with_owner else self.mapper(scope, progress)
            self.memory.finish(run_id, result)
        except Exception:
            log.exception('Trace run %s failed', run_id)
            self.memory.fail(run_id)
