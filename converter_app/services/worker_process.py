"""Durable, deadline-free supervision for local geometry processes."""
import json
import os
import subprocess
import time
from pathlib import Path


def configured_timeout(value=None):
    """Compatibility shim: conversion deadlines are no longer supported.

    Older callers and MESH_TO_CAD_JOB_TIMEOUT_SECONDS cannot stop a conversion.
    Users cancel jobs explicitly; heartbeat waits only monitor the process.
    """
    return None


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


def wait_worker(process, folder, log, timeout=None, heartbeat=30):
    """Wait until exit or explicit cancellation, retaining periodic diagnostics."""
    started = time.monotonic()
    while True:
        try:
            code = process.wait(timeout=heartbeat)
            event(log, 'EXIT', f'code={code}; elapsed={time.monotonic()-started:.1f}s; last stage: {last_stage(folder)}')
            return code
        except subprocess.TimeoutExpired:
            event(log, 'RUNNING', f'elapsed={time.monotonic()-started:.1f}s; last reported stage: {last_stage(folder)}')
