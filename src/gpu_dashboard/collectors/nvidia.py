import asyncio
import csv
import json

from gpu_dashboard.config import (
    ServerConfig,
    load_config,
)
from gpu_dashboard.collectors.ssh import SSHCollector


GPU_QUERY = (
    "LC_ALL=C nvidia-smi "
    "--query-gpu="
    "index,uuid,name,utilization.gpu,"
    "memory.used,memory.total,"
    "temperature.gpu,power.draw "
    "--format=csv,noheader,nounits"
)


def parse_number(value: str) -> float | None:
    try:
        return float(value.strip())
    except ValueError:
        return None


def parse_gpu_output(output: str) -> list[dict]:
    gpus = []

    for row in csv.reader(output.splitlines()):
        if not row:
            continue

        if len(row) != 8:
            raise ValueError(f"Invalid GPU output: {row}")

        (
            index,
            uuid,
            name,
            utilization,
            memory_used,
            memory_total,
            temperature,
            power_draw,
        ) = [value.strip() for value in row]

        used = parse_number(memory_used)
        total = parse_number(memory_total)

        memory_percent = (
            round(used / total * 100, 1)
            if used is not None and total is not None and total > 0
            else None
        )

        gpus.append({
            "index": int(index),
            "uuid": uuid,
            "name": name,
            "utilization": parse_number(utilization),
            "memory_used": used,
            "memory_total": total,
            "memory_percent": memory_percent,
            "temperature": parse_number(temperature),
            "power_draw": parse_number(power_draw),
        })

    return gpus


class NvidiaCollector:
    def __init__(self, ssh: SSHCollector):
        self.ssh = ssh

    async def collect(self, server: ServerConfig) -> dict:
        result = {
            "server_id": server.id,
            "server_name": server.name,
            "expected_gpus": server.expected_gpus,
            "gpu_model": server.gpu_model,
            "status": "ONLINE",
            "error": None,
            "gpus": [],
        }

        if not server.enabled:
            result["status"] = "DISABLED"
            return result

        response = await self.ssh.execute(
            server,
            GPU_QUERY,
        )

        if response.timed_out:
            result["status"] = "TIMEOUT"
            result["error"] = response.stderr
            return result

        if not response.success:
            result["status"] = (
                "SSH_UNREACHABLE"
                if response.returncode == 255
                else "GPU_QUERY_FAILED"
            )
            result["error"] = response.stderr or response.stdout
            return result

        try:
            result["gpus"] = parse_gpu_output(
                response.stdout
            )

            if not result["gpus"]:
                raise ValueError("No GPUs detected")

            if len(result["gpus"]) != server.expected_gpus:
                result["status"] = "GPU_COUNT_MISMATCH"

        except ValueError as e:
            result["status"] = "GPU_QUERY_FAILED"
            result["error"] = str(e)

        return result


async def main():
    config = load_config()

    ssh = SSHCollector(
        connect_timeout=config.connect_timeout,
        command_timeout=config.command_timeout,
    )

    collector = NvidiaCollector(ssh)

    results = await asyncio.gather(
        *[
            collector.collect(server)
            for server in config.servers
        ]
    )

    print(
        json.dumps(
            results,
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
