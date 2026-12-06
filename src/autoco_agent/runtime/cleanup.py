"""끝난 실행의 작업 폴더(`runs/<실행 id>/`)를 보관 기간 뒤 지운다(설계 6장)."""

from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime

from sqlalchemy import Engine

from autoco_agent.config import Settings
from autoco_agent.db import runs as repo

log = logging.getLogger(__name__)
RUN_ID = re.compile(r"^[0-9a-f]{32}$")


def remove_work_dir(settings: Settings, run_id: str) -> bool:
    """실행 폴더를 지운다. 링크를 따라가지 않고, 실행 폴더 아래의 진짜 폴더만 지운다."""
    if not RUN_ID.match(run_id):
        return False
    root = settings.runs_dir.resolve()
    target = settings.runs_dir / run_id
    if target.is_symlink():
        target.unlink()
        return True
    if not target.exists():
        return True
    if target.resolve().parent != root:
        return False
    shutil.rmtree(target)
    return True


def cleanup_work_dirs(settings: Settings, db: Engine, cutoff: datetime) -> int:
    removed = 0
    for run in repo.finished_before(db, cutoff):
        if remove_work_dir(settings, run.id):
            repo.update_run(db, run.id, work_dir_removed=True)
            removed += 1
    if removed:
        log.info("removed %d old run work folders", removed)
    return removed
