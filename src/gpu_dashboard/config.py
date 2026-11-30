from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class ServerConfig:
    id: str
    name: str
    host: str | None
    user: str | None
    port: int = 22
    identity_file: str | None = None
    expected_gpus: int = 0
    gpu_model: str | None = None
    enabled: bool = True

    collector: str = "nvidia"
    slurm_node: str | None = None
    slurm_account: str | None = None
    slurm_poll_interval: int = 60
    proxmox_poll_interval: int = 60
    proxmox_coverage_confirmed: bool = False

@dataclass
class AppConfig:
    servers: list[ServerConfig]
    poll_interval: int = 10
    connect_timeout: int = 3
    command_timeout: int = 8


def load_config(
    path: str = "configs/servers.yaml",
) -> AppConfig:
    with Path(path).open(encoding="utf-8") as f:
        data = yaml.safe_load(f)

    servers = [
        ServerConfig(**server)
        for server in data["servers"]
    ]

    for server in servers:
        if (
            server.enabled
            and server.collector != "proxmox"
            and not (server.host and server.user)
        ):
            raise ValueError(
                f"Missing SSH configuration: {server.id}"
            )

    return AppConfig(
        servers=servers,
        poll_interval=data.get("poll_interval", 10),
        connect_timeout=data.get("connect_timeout", 3),
        command_timeout=data.get("command_timeout", 8),
    )
