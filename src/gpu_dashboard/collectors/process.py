import asyncio
import json
import shlex
from pathlib import PurePosixPath

from gpu_dashboard.config import ServerConfig, load_config
from gpu_dashboard.collectors.ssh import SSHCollector


REMOTE_SCRIPT = """
import csv
import json
import os
import subprocess
import sys


result = subprocess.run(
    [
        "nvidia-smi",
        "--query-compute-apps=gpu_uuid,pid,process_name,used_gpu_memory",
        "--format=csv,noheader,nounits",
    ],
    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    universal_newlines=True,
)

if result.returncode != 0:
    print(result.stderr or result.stdout, file=sys.stderr)
    sys.exit(1)


process_cache = {}


def get_process(pid):
    if pid in process_cache:
        return process_cache[pid]

    result = subprocess.run(
        [
            "ps", "-ww", "-p", str(pid),
            "-o", "pid=",
            "-o", "ppid=",
            "-o", "user:64=",
            "-o", "etime=",
            "-o", "args=",
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True,
    )

    fields = result.stdout.strip().split(None, 4)

    if len(fields) < 5:
        process_cache[pid] = None
        return None

    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        cwd = None

    info = {
        "pid": int(fields[0]),
        "ppid": int(fields[1]),
        "user": fields[2],
        "elapsed": fields[3],
        "command": fields[4],
        "cwd": cwd,
    }

    process_cache[pid] = info
    return info


def get_parents(pid, max_depth=3):
    parents = []
    visited = {pid}
    current = get_process(pid)

    for _ in range(max_depth):
        if current is None:
            break

        ppid = current["ppid"]

        if ppid <= 1 or ppid in visited:
            break

        visited.add(ppid)
        current = get_process(ppid)

        if current is None:
            break

        parents.append(current)

    return parents


processes = []

for row in csv.reader(result.stdout.splitlines()):
    if not row:
        continue

    if len(row) != 4:
        raise ValueError(f"Invalid process output: {row}")

    gpu_uuid, pid, process_name, memory = [
        value.strip() for value in row
    ]

    pid = int(pid)

    try:
        memory_used = float(memory)
    except ValueError:
        memory_used = None

    info = get_process(pid)

    processes.append({
        "gpu_uuid": gpu_uuid,
        "pid": pid,
        "process_name": process_name,
        "memory_used": memory_used,
        "user": info["user"] if info else None,
        "ppid": info["ppid"] if info else None,
        "elapsed": info["elapsed"] if info else None,
        "command": info["command"] if info else None,
        "cwd": info["cwd"] if info else None,
        "parents": get_parents(pid),
    })


print(json.dumps(processes))
"""


PROCESS_QUERY = (
    "LC_ALL=C python3 -c "
    + shlex.quote(REMOTE_SCRIPT)
)


def find_python_file(command: str | None) -> str | None:
    if not command:
        return None

    try:
        tokens = shlex.split(command)
    except ValueError:
        return None

    for token in tokens:
        if (
            token.endswith(".py")
            and not token.startswith("-")
            and not any(char.isspace() for char in token)
        ):
            return token

    return None


def enrich_process(process: dict) -> dict:
    candidates = [process, *process.get("parents", [])]

    process["file"] = None
    process["file_path"] = None
    process["file_source_pid"] = None
    process["resolved_command"] = process.get("command")

    for candidate in candidates:
        file_path = find_python_file(candidate.get("command"))

        if file_path:
            process["file"] = PurePosixPath(file_path).name
            process["file_path"] = file_path
            process["file_source_pid"] = candidate["pid"]
            process["resolved_command"] = candidate["command"]
            break

    return process


class ProcessCollector:
    def __init__(self, ssh: SSHCollector):
        self.ssh = ssh

    async def collect(self, server: ServerConfig) -> dict:
        result = {
            "server_id": server.id,
            "server_name": server.name,
            "status": "ONLINE",
            "error": None,
            "processes": [],
        }

        if not server.enabled:
            result["status"] = "DISABLED"
            return result

        response = await self.ssh.execute(
            server,
            PROCESS_QUERY,
        )

        if response.timed_out:
            result["status"] = "TIMEOUT"
            result["error"] = response.stderr
            return result

        if not response.success:
            result["status"] = (
                "SSH_UNREACHABLE"
                if response.returncode == 255
                else "PROCESS_QUERY_FAILED"
            )
            result["error"] = response.stderr or response.stdout
            return result

        try:
            processes = json.loads(response.stdout)

            if not isinstance(processes, list):
                raise ValueError("Invalid process data")

            result["processes"] = [
                enrich_process(process)
                for process in processes
            ]

        except (ValueError, TypeError, KeyError) as e:
            result["status"] = "PROCESS_QUERY_FAILED"
            result["error"] = str(e)

        return result


async def main():
    config = load_config()

    ssh = SSHCollector(
        connect_timeout=config.connect_timeout,
        command_timeout=config.command_timeout,
    )

    collector = ProcessCollector(ssh)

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
