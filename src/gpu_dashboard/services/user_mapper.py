import shlex
from pathlib import PurePosixPath


class UserMapper:
    def __init__(self, max_depth: int = 4):
        self.max_depth = max_depth

    def shorten_path(self, value: str | None) -> str | None:
        if not value or not value.startswith("/"):
            return None

        path = PurePosixPath(value)
        parts = path.parts[1:]

        if not parts:
            return None

        shortened = "/" + "/".join(parts[:self.max_depth])

        if len(parts) > self.max_depth:
            shortened += "/…"

        return shortened

    def resolve(self, server_id: str, process: dict) -> dict:
        candidates = [
            process,
            *process.get("parents", []),
        ]

        # 1. Working directory
        for candidate in candidates:
            cwd = candidate.get("cwd")
            display_path = self.shorten_path(cwd)

            if display_path:
                return {
                    "display_user": display_path,
                    "display_path": display_path,
                    "full_path": cwd,
                    "user_source": "workspace_folder",
                }

        # 2. Executable directory
        for candidate in candidates:
            command = candidate.get("command") or ""

            try:
                tokens = shlex.split(command)
            except ValueError:
                continue

            if not tokens:
                continue

            executable = tokens[0]

            if not executable.startswith((
                "/home/",
                "/hdd_data/",
                "/data/",
                "/mnt/",
                "/workspace/",
            )):
                continue

            executable_dir = str(
                PurePosixPath(executable).parent
            )

            display_path = self.shorten_path(executable_dir)

            if display_path:
                return {
                    "display_user": display_path,
                    "display_path": display_path,
                    "full_path": executable_dir,
                    "user_source": "command_path",
                }

        # 3. OS account fallback
        account = process.get("user")

        return {
            "display_user": (
                f"확인 불가 ({account})"
                if account else "확인 불가"
            ),
            "display_path": None,
            "full_path": None,
            "user_source": (
                "os_account" if account else "unknown"
            ),
        }
