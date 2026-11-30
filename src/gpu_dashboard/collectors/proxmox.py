import os
import json
import ssl
import urllib.request
from datetime import datetime, timezone


from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.getenv(
    "PROXMOX_URL", "https://192.168.0.6:8006"
).rstrip("/") + "/api2/json"

TOKEN_ID = os.getenv("PROXMOX_TOKEN_ID")
CA_FILE = os.getenv("PROXMOX_CA_FILE")

NODE = "ws"

TARGET_GPUS = {
    "GPU0-5090": "RTX 5090 - 1",
    "GPU1-5090": "RTX 5090 - 2",
}


def parse_properties(value):
    result = {}

    for item in value.split(","):
        if "=" in item:
            key, val = item.split("=", 1)
            result[key] = val
        else:
            result["host"] = item

    return result


def normalize_pci(address):
    return address.lower().split(".")[0]


def collect_proxmox(secret=None, coverage_confirmed=False):
    secret = secret or os.getenv("PROXMOX_TOKEN_SECRET")

    if not secret or not TOKEN_ID or not CA_FILE:
        raise RuntimeError("Proxmox environment variables are missing")

    context = ssl.create_default_context(cafile=CA_FILE)

    def get(endpoint):
        request = urllib.request.Request(
            BASE_URL + endpoint,
            headers={
                "Authorization":
                    f"PVEAPIToken={TOKEN_ID}={secret}"
            },
        )

        with urllib.request.urlopen(
            request,
            context=context,
            timeout=8,
        ) as response:
            return json.load(response)["data"]

    mappings = get("/cluster/mapping/pci")
    vms = get(f"/nodes/{NODE}/qemu")

    gpu_addresses = {}

    for mapping in mappings:
        if mapping["id"] not in TARGET_GPUS:
            continue

        for entry in mapping.get("map", []):
            props = parse_properties(entry)

            if props.get("node") == NODE and props.get("path"):
                gpu_addresses[mapping["id"]] = normalize_pci(
                    props["path"]
                )

    assignments = {
        mapping_id: [] for mapping_id in TARGET_GPUS
    }

    complete = True

    for vm in vms:
        vmid = vm["vmid"]

        try:
            config = get(
                f"/nodes/{NODE}/qemu/{vmid}/config?current=1"
            )
        except (OSError, ValueError, KeyError):
            complete = False
            continue

        for key, value in config.items():
            if not key.startswith("hostpci"):
                continue

            props = parse_properties(value)

            for mapping_id in TARGET_GPUS:
                mapped = props.get("mapping") == mapping_id

                direct = any(
                    normalize_pci(address)
                    == gpu_addresses.get(mapping_id)
                    for address in props.get("host", "").split(";")
                    if address
                )

                if mapped or direct:
                    assignments[mapping_id].append({
                        "vmid": vmid,
                        "name": vm.get("name") or f"VM {vmid}",
                        "status": vm.get("status", "unknown"),
                    })

    gpus = []

    for mapping_id, name in TARGET_GPUS.items():
        assigned_vms = assignments[mapping_id]

        running = [
            vm for vm in assigned_vms
            if vm["status"] == "running"
        ]

        stopped = [
            vm for vm in assigned_vms
            if vm["status"] == "stopped"
        ]

        if len(running) == 1 and mapping_id in gpu_addresses:
            status = "ALLOCATED"
        elif (
            running
            or mapping_id not in gpu_addresses
            or not complete
            or not coverage_confirmed
            or len(stopped) != len(assigned_vms)
        ):
            status = "UNKNOWN"
        else:
            status = "UNALLOCATED"

        gpus.append({
            "name": name,
            "mapping": mapping_id,
            "pci_address": gpu_addresses.get(mapping_id),
            "status": status,
            "running_vms": running,
            "stopped_vms": stopped,
        })

    return {
        "server_id": "proxmox",
        "model": "RTX 5090",
        "node": NODE,
        "total": len(gpus),
        "allocated": sum(
            gpu["status"] == "ALLOCATED" for gpu in gpus
        ),
        "unallocated": sum(
            gpu["status"] == "UNALLOCATED" for gpu in gpus
        ),
        "unknown": sum(
            gpu["status"] == "UNKNOWN" for gpu in gpus
        ),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "gpus": gpus,
    }


if __name__ == "__main__":

    print(json.dumps(
        collect_proxmox(),
        indent=2,
        ensure_ascii=False,
    ))
