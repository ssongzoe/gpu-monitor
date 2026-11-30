from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from gpu_dashboard.config import load_config
from gpu_dashboard.services.monitor import GPUMonitor
from gpu_dashboard.services.cache import GPUCache


STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config()
    monitor = GPUMonitor(config)
    cache = GPUCache(monitor)

    app.state.cache = cache

    await cache.start()

    try:
        yield
    finally:
        await cache.stop()


app = FastAPI(
    title="GPU Dashboard",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


app.mount(
    "/static",
    StaticFiles(directory=STATIC_DIR),
    name="static",
)


def public_process(process: dict) -> dict:
    fields = (
        "pid",
        "ppid",
        "process_name",
        "memory_used",
        "user",
        "elapsed",
        "cwd",
        "file",
        "file_path",
        "display_user",
        "display_path",
        "full_path",
        "user_source",
    )

    return {
        key: process.get(key)
        for key in fields
    }


def public_gpu(gpu: dict) -> dict:
    fields = (
        "id",
        "index",
        "uuid",
        "name",
        "server_id",
        "server_name",
        "utilization",
        "memory_used",
        "memory_total",
        "memory_percent",
        "temperature",
        "power_draw",
        "status",
        "status_label",
        "process_count",
        "process_query_ok",
        "workspaces",
        "unresolved_process_count",
    )

    result = {
        key: gpu.get(key)
        for key in fields
    }

    result["processes"] = [
        public_process(process)
        for process in gpu.get("processes", [])
    ]

    return result


def public_server(server: dict) -> dict:
    fields = (
        "server_id",
        "server_name",
        "expected_gpus",
        "gpu_model",
        "status",
        "status_label",
        "process_status",
    )

    result = {
        key: server.get(key)
        for key in fields
    }

    group = server.get("slurm")

    result["detected_gpus"] = (
        group["total"] if group["detected"] else 0
    ) if group else len(server.get("gpus", []))

    if server.get("proxmox"):
        result["detected_gpus"] = server["proxmox"]["detected_count"]

    return result


def public_proxmox_group(group: dict) -> dict:
    fields = (
        "id", "server_id", "server_name", "model", "node",
        "total", "allocated", "unallocated", "unknown",
        "detected", "detected_count", "status", "poll_interval",
        "allocation_percent", "updated_at",
    )
    result = {key: group.get(key) for key in fields}
    result["gpus"] = [
        {
            "name": gpu.get("name"),
            "mapping": gpu.get("mapping"),
            "pci_address": gpu.get("pci_address"),
            "status": gpu.get("status"),
            "running_vms": [
                {key: vm.get(key) for key in ("vmid", "name", "status")}
                for vm in gpu.get("running_vms", [])
            ],
            "stopped_vm_count": len(gpu.get("stopped_vms", [])),
        }
        for gpu in group.get("gpus", [])
    ]
    return result


@app.get("/")
async def index():
    return FileResponse(
        STATIC_DIR / "index.html"
    )


@app.get("/api/gpus")
async def get_gpus():
    cache = app.state.cache
    data = cache.get()

    if data is None:
        return JSONResponse(
            status_code=503,
            content={
                "ready": False,
                "message": "GPU 정보를 수집하고 있습니다.",
            },
        )

    return {
        "ready": True,
        "updated_at": data["updated_at"],
        "poll_interval": data["poll_interval"],
        "stale": data["stale"],
        "age_seconds": data["age_seconds"],
        "refresh_error": data["refresh_error"],
        "summary": data["summary"],
        "slurm_groups": data.get("slurm_groups", []),
        "proxmox_groups": [
            public_proxmox_group(group)
            for group in data.get("proxmox_groups", [])
        ],
        "servers": [
            public_server(server)
            for server in data["servers"]
        ],
        "gpus": [
            public_gpu(gpu)
            for gpu in data["gpus"]
        ],
    }


@app.get("/api/health")
async def health():
    cache = app.state.cache
    data = cache.get()

    return {
        "status": "running",
        "ready": cache.ready,
        "stale": data["stale"] if data else None,
        "poll_interval": cache.poll_interval,
    }
