"""Small, local-only worker provenance and timing records."""
import os
import platform
import sys
import time

_STARTED_WALL = time.perf_counter()
_STARTED_CPU = time.process_time()
_THREAD_KEYS = ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS')


def stage_metrics():
    return {'worker_pid': os.getpid(),
            'worker_elapsed_seconds': round(time.perf_counter() - _STARTED_WALL, 6),
            'worker_cpu_seconds': round(time.process_time() - _STARTED_CPU, 6)}


def runtime_record(action):
    import numpy
    import trimesh
    return {'action': action, 'worker_pid': os.getpid(),
            'executable': sys.executable, 'frozen': bool(getattr(sys, 'frozen', False)),
            'python_version': platform.python_version(), 'numpy_version': numpy.__version__,
            'trimesh_version': trimesh.__version__, 'logical_cpu_count': os.cpu_count(),
            'thread_environment': {key: os.environ[key] for key in _THREAD_KEYS if key in os.environ}}
