"""Durable supervision for local geometry processes."""
import json
import math
import os
import subprocess
import time
from pathlib import Path


def configured_timeout(value=None):
    seconds = float(os.environ.get('MESH_TO_CAD_JOB_TIMEOUT_SECONDS', '3600') if value is None else value)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError('MESH_TO_CAD_JOB_TIMEOUT_SECONDS must be finite and nonnegative (0 disables timeout)')
    return seconds or None


def event(log, kind, message):
    line = f'[{time.strftime("%Y-%m-%dT%H:%M:%S")}] {kind}: {message}\n'
    log.write(line.encode('utf8'))
    log.flush()
    os.fsync(log.fileno())


def last_stage(folder):
    try:
        progress = json.loads((Path(folder) / 'progress.json').read_text(encoding='utf8'))
        return f'{progress["stage"]}: {progress.get("message", "")}'
    except (OSError, ValueError, KeyError):
        return 'worker startup (no stage reported yet)'


def wait_worker(process, folder, log, timeout, heartbeat=30):
    started = time.monotonic()
    while True:
        elapsed = time.monotonic() - started
        remaining = None if timeout is None else timeout - elapsed
        if remaining is not None and remaining <= 0:
            process.kill()
            process.wait()
            message = f'Job exceeded configured {timeout:g}s limit; last stage: {last_stage(folder)}'
            event(log, 'TIMEOUT', message)
            raise RuntimeError(message)
        try:
            code = process.wait(timeout=heartbeat if remaining is None else min(heartbeat, remaining))
            event(log, 'EXIT', f'code={code}; elapsed={time.monotonic()-started:.1f}s; last stage: {last_stage(folder)}')
            return code
        except subprocess.TimeoutExpired:
            event(log, 'RUNNING', f'elapsed={time.monotonic()-started:.1f}s; last reported stage: {last_stage(folder)}')
