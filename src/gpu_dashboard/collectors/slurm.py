import asyncio
import json
import re
import shlex
import time

from datetime import UTC, datetime
from pathlib import PurePosixPath

from gpu_dashboard.config import ServerConfig, load_config
from gpu_dashboard.collectors.ssh import SSHCollector
from gpu_dashboard.services.user_mapper import UserMapper


def get_field(output: str, key: str) -> str | None:
    match = re.search(
        rf"(?:^|\s){re.escape(key)}=([^\s]*)",
        output,
    )
    return match.group(1) if match else None


def get_gpu_count(tres: str) -> int:
    resources = {}

    for item in tres.split(","):
        key, sep, value = item.partition("=")

        if sep:
            resources[key] = value

    # Prefer aggregate GPU count to avoid double counting.
    if "gres/gpu" in resources:
        return int(resources["gres/gpu"])

    return sum(
        int(value)
        for key, value in resources.items()
        if key.startswith("gres/gpu:")
    )


def parse_node(output: str, expected_gpus: int) -> dict:
    configured = get_field(output, "CfgTRES")
    allocated = get_field(output, "AllocTRES")
    state = get_field(output, "State")

    if configured is None or allocated is None or not state:
        raise ValueError("Incomplete Slurm node data")

    total = get_gpu_count(configured)
    used = get_gpu_count(allocated)

    if total != expected_gpus:
        raise ValueError(
            f"Expected {expected_gpus} GPUs, found {total}"
        )

    if not 0 <= used <= total:
        raise ValueError("Invalid GPU allocation count")

    # Do not treat drained or unavailable nodes as free.
    healthy = state in {"IDLE", "MIXED", "ALLOCATED"}

    return {
        "total": total,
        "allocated": used,
        "unallocated": total - used if healthy else 0,
        "unknown": 0 if healthy else total - used,
        "allocation_percent": round(used / total * 100, 1),
        "node_state": state,
        "detected": True,
    }


def parse_jobs(output: str) -> list[dict]:
    jobs = []
    mapper = UserMapper(max_depth=4)

    for line in output.splitlines():
        if not line.strip():
            continue

        fields = [
            field.strip()
            for field in line.split("|", 6)
        ]

        if len(fields) != 7:
            raise ValueError("Invalid Slurm job output")

        (
            job_id,
            name,
            state,
            elapsed,
            end_time,
            cwd,
            command,
        ) = fields

        cwd = cwd if cwd.startswith("/") else None

        script = None

        # Expose only script filename, not raw command arguments.
        try:
            tokens = shlex.split(command)
            if tokens and tokens[0].startswith("/"):
                script = PurePosixPath(tokens[0]).name
        except ValueError:
            pass

        jobs.append({
            "job_id": job_id,
            "name": name,
            "state": state,
            "elapsed": elapsed,
            "end_time": end_time,
            "cwd": cwd,
            "display_path": mapper.shorten_path(cwd),
            "script": script,
        })

    return jobs


class SlurmCollector:
    def __init__(self, ssh: SSHCollector):
        self.ssh = ssh
        self.cache = {}
        self.last_poll = {}

    async def collect(self, server: ServerConfig) -> dict:
        now = time.monotonic()

        previous = self.last_poll.get(server.id)

        if (
            previous is not None
            and server.id in self.cache
            and now - previous < server.slurm_poll_interval
        ):
            return self.cache[server.id]

        result = await self._collect(server)

        self.cache[server.id] = result
        self.last_poll[server.id] = time.monotonic()

        return result

    async def _collect(self, server: ServerConfig) -> dict:
        result = {
            "id": f"{server.id}:slurm",
            "server_id": server.id,
            "server_name": server.name,
            "node": server.slurm_node,
            "model": server.gpu_model or "GPU",
            "total": server.expected_gpus,
            "allocated": 0,
            "unallocated": 0,
            "unknown": server.expected_gpus,
            "allocation_percent": None,
            "node_state": None,
            "detected": False,
            "status": "GPU_QUERY_FAILED",
            "jobs_ok": False,
            "jobs": [],
            "updated_at": datetime.now(UTC).isoformat(),
            "poll_interval": server.slurm_poll_interval,
        }

        if not server.slurm_node:
            return result

        node = shlex.quote(server.slurm_node)

        node_command = (
            f"LC_ALL=C scontrol -o show node {node}"
        )

        job_command = (
            "LC_ALL=C squeue --noheader "
            f"--nodelist={node} "
            "--states=RUNNING,COMPLETING,SUSPENDED,CONFIGURING "
            "--format='%i|%j|%T|%M|%e|%Z|%o'"
        )

        if server.slurm_account:
            account = shlex.quote(server.slurm_account)
            job_command += f" --account={account}"

        node_result, job_result = await asyncio.gather(
            self.ssh.execute(server, node_command),
            self.ssh.execute(server, job_command),
        )

        if not node_result.success:
            if node_result.timed_out:
                result["status"] = "TIMEOUT"
            elif node_result.returncode == 255:
                result["status"] = "SSH_UNREACHABLE"

            return result

        try:
            result.update(
                parse_node(
                    node_result.stdout,
                    server.expected_gpus,
                )
            )

            result["status"] = "ONLINE"

        except ValueError:
            return result

        if job_result.success:
            try:
                result["jobs"] = parse_jobs(
                    job_result.stdout
                )
                result["jobs_ok"] = True
            except ValueError:
                pass

        return result


async def main():
    config = load_config()

    ssh = SSHCollector(
        connect_timeout=config.connect_timeout,
        command_timeout=config.command_timeout,
    )

    collector = SlurmCollector(ssh)

    for server in config.servers:
        if server.enabled and server.collector == "slurm":
            result = await collector.collect(server)

            print(json.dumps(
                result,
                indent=2,
                ensure_ascii=False,
            ))


if __name__ == "__main__":
    asyncio.run(main())
