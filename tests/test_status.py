from gpu_dashboard.schemas import GPUStatus
from gpu_dashboard.services.monitor import (
    determine_gpu_status,
)


def test_active_compute():
    gpu = {
        "utilization": 99,
        "memory_used": 78000,
    }

    assert determine_gpu_status(
        gpu, []
    ) == GPUStatus.ACTIVE


def test_active_process_with_zero_utilization():
    gpu = {
        "utilization": 0,
        "memory_used": 53000,
    }

    processes = [
        {"pid": 1234}
    ]

    assert determine_gpu_status(
        gpu, processes
    ) == GPUStatus.ACTIVE


def test_idle_gpu():
    gpu = {
        "utilization": 0,
        "memory_used": 1,
    }

    assert determine_gpu_status(
        gpu, []
    ) == GPUStatus.IDLE


def test_occupied_gpu():
    gpu = {
        "utilization": 0,
        "memory_used": 4000,
    }

    assert determine_gpu_status(
        gpu, []
    ) == GPUStatus.OCCUPIED


def test_missing_gpu_metrics():
    gpu = {
        "utilization": None,
        "memory_used": None,
    }

    assert determine_gpu_status(
        gpu, []
    ) == GPUStatus.UNKNOWN


def test_process_query_failed():
    gpu = {
        "utilization": 0,
        "memory_used": 1,
    }

    assert determine_gpu_status(
        gpu,
        [],
        process_query_ok=False,
    ) == GPUStatus.UNKNOWN


def test_desktop_graphics_memory():
    gpu = {
        "utilization": 0,
        "memory_used": 8,
    }

    assert determine_gpu_status(
        gpu, []
    ) == GPUStatus.IDLE
