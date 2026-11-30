import asyncio
import json
from time import monotonic
from collections import Counter, defaultdict
from datetime import UTC, datetime

from gpu_dashboard.config import (
    AppConfig,
    ServerConfig,
    load_config,
)
from gpu_dashboard.collectors.ssh import SSHCollector
from gpu_dashboard.collectors.nvidia import NvidiaCollector
from gpu_dashboard.collectors.process import ProcessCollector
from gpu_dashboard.collectors.slurm import SlurmCollector
from gpu_dashboard.collectors.proxmox import collect_proxmox
from gpu_dashboard.services.user_mapper import UserMapper
from gpu_dashboard.schemas import (
    GPUStatus,
    GPU_STATUS_LABELS,
    SERVER_STATUS_LABELS,
)


IDLE_MEMORY_THRESHOLD = 256


def determine_gpu_status(
    gpu: dict,
    processes: list[dict],
    process_query_ok: bool = True,
) -> GPUStatus:

    utilization = gpu.get("utilization")
    memory_used = gpu.get("memory_used")

    # Compute process exists
    if processes:
        return GPUStatus.ACTIVE

    # GPU computation detected
    if utilization is not None and utilization > 0:
        return GPUStatus.ACTIVE

    # Significant memory occupation
    if (
        memory_used is not None
        and memory_used >= IDLE_MEMORY_THRESHOLD
    ):
        return GPUStatus.OCCUPIED

    # Cannot safely determine availability
    if (
        not process_query_ok
        or utilization is None
        or memory_used is None
    ):
        return GPUStatus.UNKNOWN

    return GPUStatus.IDLE


class GPUMonitor:
    def __init__(self, config: AppConfig):
        self.config = config

        self.ssh = SSHCollector(
            connect_timeout=config.connect_timeout,
            command_timeout=config.command_timeout,
        )

        self.nvidia = NvidiaCollector(self.ssh)
        self.process = ProcessCollector(self.ssh)
        self.slurm = SlurmCollector(self.ssh)
        self._proxmox_cache = {}
        self.user_mapper = UserMapper(max_depth=4)

    async def collect_proxmox_server(
        self,
        server: ServerConfig,
    ) -> dict:
        cached = self._proxmox_cache.get(server.id)

        if cached and monotonic() - cached[0] < server.proxmox_poll_interval:
            return cached[1]

        try:
            group = await asyncio.wait_for(
                asyncio.to_thread(
                    collect_proxmox,
                    coverage_confirmed=server.proxmox_coverage_confirmed,
                ),
                timeout=self.config.command_timeout,
            )

            if (
                group["total"] != server.expected_gpus
                or len(group["gpus"]) != server.expected_gpus
                or group["allocated"] + group["unallocated"]
                + group["unknown"] != server.expected_gpus
            ):
                raise ValueError("Unexpected Proxmox GPU count")

            group = dict(group)
            group["detected_count"] = sum(
                bool(gpu.get("pci_address"))
                for gpu in group["gpus"]
            )
            status = (
                "ONLINE"
                if group["detected_count"] == server.expected_gpus
                else "GPU_COUNT_MISMATCH"
            )

        except Exception:
            # Do not expose request credentials or reuse stale allocation data.
            status = "GPU_QUERY_FAILED"
            group = {
                "node": "ws",
                "total": server.expected_gpus,
                "allocated": 0,
                "unallocated": 0,
                "unknown": server.expected_gpus,
                "detected_count": 0,
                "updated_at": datetime.now(UTC).isoformat(),
                "gpus": [],
            }

        group.update({
            "id": f"{server.id}:group",
            "server_id": server.id,
            "server_name": server.name,
            "model": server.gpu_model,
            "status": status,
            "detected": group["detected_count"] == group["total"],
            "poll_interval": server.proxmox_poll_interval,
            "allocation_percent": (
                100 * group["allocated"] / group["total"]
                if group["total"] else None
            ),
        })

        result = {
            "server_id": server.id,
            "server_name": server.name,
            "expected_gpus": server.expected_gpus,
            "gpu_model": server.gpu_model,
            "status": status,
            "status_label": SERVER_STATUS_LABELS.get(status, "확인 불가"),
            "error": None,
            "process_status": None,
            "process_error": None,
            "gpus": [],
            "proxmox": group,
        }

        self._proxmox_cache[server.id] = (monotonic(), result)
        return result

    async def collect_server(
        self,
        server: ServerConfig,
    ) -> dict:

        if server.collector == "proxmox":
            return await self.collect_proxmox_server(server)

        if server.collector == "slurm":
            group = await self.slurm.collect(server)
            return {
                "server_id": server.id,
                "server_name": server.name,
                "expected_gpus": server.expected_gpus,
                "gpu_model": server.gpu_model,
                "status": group["status"],
                "status_label": SERVER_STATUS_LABELS.get(
                    group["status"], "확인 불가"
                ),
                "error": None,
                "process_status": (
                    "ONLINE" if group["jobs_ok"]
                    else "PROCESS_QUERY_FAILED"
                ),
                "process_error": None,
                "gpus": [],
                "slurm": group,
            }

        gpu_result, process_result = await asyncio.gather(
            self.nvidia.collect(server),
            self.process.collect(server),
            return_exceptions=True,
        )

        if isinstance(gpu_result, Exception):
            gpu_result = {
                "status": "GPU_QUERY_FAILED",
                "error": str(gpu_result),
                "gpus": [],
            }

        if isinstance(process_result, Exception):
            process_result = {
                "status": "PROCESS_QUERY_FAILED",
                "error": str(process_result),
                "processes": [],
            }

        server_status = gpu_result["status"]

        result = {
            "server_id": server.id,
            "server_name": server.name,
            "expected_gpus": server.expected_gpus,
            "gpu_model": server.gpu_model,
            "status": server_status,
            "status_label": SERVER_STATUS_LABELS.get(
                server_status, "확인 불가"
            ),
            "error": gpu_result.get("error"),
            "process_status": process_result["status"],
            "process_error": process_result.get("error"),
            "gpus": [],
        }

        # Group processes by GPU UUID
        process_map = defaultdict(list)

        for process in process_result["processes"]:
            process = dict(process)

            path_info = self.user_mapper.resolve(
                server.id,
                process,
            )

            process.update(path_info)

            process_map[process["gpu_uuid"]].append(
                process
            )

        process_query_ok = (
            process_result["status"] == "ONLINE"
        )

        # Merge GPU metrics and processes
        for gpu in gpu_result["gpus"]:
            gpu = dict(gpu)

            processes = process_map.get(
                gpu["uuid"], []
            )

            status = determine_gpu_status(
                gpu,
                processes,
                process_query_ok,
            )

            # Deduplicate workspace paths
            workspaces = list(dict.fromkeys(
                process["display_path"]
                for process in processes
                if process.get("display_path")
            ))

            unresolved_count = sum(
                not process.get("display_path")
                for process in processes
            )

            gpu.update({
                "id": f"{server.id}:{gpu['uuid']}",
                "server_id": server.id,
                "server_name": server.name,
                "status": status.value,
                "status_label": GPU_STATUS_LABELS[status],
                "process_count": len(processes),
                "processes": processes,
                "process_query_ok": process_query_ok,
                "workspaces": workspaces,
                "unresolved_process_count": unresolved_count,
            })

            result["gpus"].append(gpu)

        return result

    async def collect_all(self) -> dict:
        enabled_servers = [
            server
            for server in self.config.servers
            if server.enabled
        ]

        servers = await asyncio.gather(
            *[
                self.collect_server(server)
                for server in enabled_servers
            ]
        )

        gpus = [
            gpu
            for server in servers
            for gpu in server["gpus"]
        ]

        # Active GPUs first
        status_order = {
            GPUStatus.ACTIVE.value: 0,
            GPUStatus.OCCUPIED.value: 1,
            GPUStatus.IDLE.value: 2,
            GPUStatus.UNKNOWN.value: 3,
        }

        gpus.sort(
            key=lambda gpu: (
                status_order[gpu["status"]],
                gpu["server_id"],
                gpu["index"],
            )
        )

        counts = Counter(
            gpu["status"]
            for gpu in gpus
        )

        missing_gpus = sum(
            max(
                server["expected_gpus"]
                - len(server["gpus"]),
                0,
            )
            for server in servers
            if not server.get("slurm") and not server.get("proxmox")
        )

        slurm_groups = [
            server["slurm"]
            for server in servers
            if server.get("slurm")
        ]

        slurm_total = sum(g["total"] for g in slurm_groups)
        slurm_allocated = sum(g["allocated"] for g in slurm_groups)
        slurm_unallocated = sum(g["unallocated"] for g in slurm_groups)
        slurm_unknown = sum(g["unknown"] for g in slurm_groups)
        slurm_detected = sum(
            g["total"] for g in slurm_groups if g["detected"]
        )

        proxmox_groups = [
            server["proxmox"]
            for server in servers
            if server.get("proxmox")
        ]
        proxmox_total = sum(g["total"] for g in proxmox_groups)
        proxmox_allocated = sum(g["allocated"] for g in proxmox_groups)
        proxmox_unallocated = sum(g["unallocated"] for g in proxmox_groups)
        proxmox_unknown = sum(g["unknown"] for g in proxmox_groups)
        proxmox_detected = sum(g["detected_count"] for g in proxmox_groups)

        summary = {
            "total": len(gpus) + missing_gpus + slurm_total + proxmox_total,
            "detected": len(gpus) + slurm_detected + proxmox_detected,
            "active": counts["ACTIVE"],
            "occupied": counts["OCCUPIED"],
            "idle": counts["IDLE"],
            "unknown": (
                counts["UNKNOWN"] + missing_gpus + slurm_unknown + proxmox_unknown
            ),
            "missing": (
                missing_gpus + slurm_total - slurm_detected
                + proxmox_total - proxmox_detected
            ),
            "slurm_allocated": slurm_allocated,
            "slurm_unallocated": slurm_unallocated,
            "slurm_unknown": slurm_unknown,
            "proxmox_allocated": proxmox_allocated,
            "proxmox_unallocated": proxmox_unallocated,
            "proxmox_unknown": proxmox_unknown,
            "allocated": slurm_allocated + proxmox_allocated,
            "unallocated": slurm_unallocated + proxmox_unallocated,
        }

        return {
            "updated_at": datetime.now(UTC).isoformat(),
            "poll_interval": self.config.poll_interval,
            "summary": summary,
            "servers": servers,
            "gpus": gpus,
            "slurm_groups": slurm_groups,
            "proxmox_groups": proxmox_groups,
        }


async def main():
    config = load_config()
    monitor = GPUMonitor(config)

    data = await monitor.collect_all()

    print(json.dumps(
        data,
        indent=2,
        ensure_ascii=False,
    ))


if __name__ == "__main__":
    asyncio.run(main())
