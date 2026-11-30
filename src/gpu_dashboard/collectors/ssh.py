import asyncio
from dataclasses import dataclass
from pathlib import Path

from gpu_dashboard.config import ServerConfig


@dataclass
class SSHResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False

    @property
    def success(self) -> bool:
        return self.returncode == 0


class SSHCollector:
    def __init__(
        self,
        connect_timeout: int = 3,
        command_timeout: int = 8,
    ):
        self.connect_timeout = connect_timeout
        self.command_timeout = command_timeout

    def build_command(
        self,
        server: ServerConfig,
        command: str,
    ) -> list[str]:
        args = [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=yes",
            "-o", f"ConnectTimeout={self.connect_timeout}",
            "-o", "ServerAliveInterval=3",
            "-o", "ServerAliveCountMax=1",
            "-p", str(server.port),
        ]

        if server.identity_file:
            key_path = Path(server.identity_file).expanduser()

            args.extend([
                "-i", str(key_path),
                "-o", "IdentitiesOnly=yes",
            ])

        args.extend([
            f"{server.user}@{server.host}",
            command,
        ])

        return args

    async def execute(
        self,
        server: ServerConfig,
        command: str,
    ) -> SSHResult:
        if not server.enabled:
            return SSHResult(
                returncode=-1,
                stderr="Server disabled",
            )

        args = self.build_command(server, command)

        try:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as e:
            return SSHResult(
                returncode=-1,
                stderr=str(e),
            )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=self.command_timeout,
            )

        except asyncio.TimeoutError:
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

            await process.communicate()

            return SSHResult(
                returncode=-1,
                stderr="SSH command timed out",
                timed_out=True,
            )

        return SSHResult(
            returncode=process.returncode,
            stdout=stdout.decode(errors="replace").strip(),
            stderr=stderr.decode(errors="replace").strip(),
        )
