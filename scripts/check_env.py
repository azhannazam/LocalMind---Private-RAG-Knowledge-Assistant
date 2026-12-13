"""Checks whether this computer is ready for LocalMind. Needs nothing but Python itself.

    python scripts/check_env.py

It only looks: nothing is installed, changed or sent anywhere except one question to Ollama.
"""

import ipaddress
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IN_CONTAINER = Path("/.dockerenv").exists()
OK, NOTE, PROBLEM = "ok     ", "note   ", "PROBLEM"
DEFAULTS = {
    "HOST": "127.0.0.1",
    "FRONTEND_PORT": "3000",
    "BACKEND_PORT": "8000",
    "DATA_DIR": "./data",
    "OLLAMA_BASE_URL": "http://localhost:11434",
    "LLM_MODEL": "qwen2.5:7b",
    "EMBEDDING_PROVIDER": "ollama",
    "EMBEDDING_MODEL": "nomic-embed-text",
    "OCR_ENABLED": "false",
}
Finding = tuple[str, str]


def read_env(path: Path) -> dict[str, str]:
    values = dict(DEFAULTS)
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and not line.lstrip().startswith("#") and value.strip():
                values[key.strip()] = value.strip().strip("\"'")
    return values | {key: os.environ[key] for key in DEFAULTS if os.environ.get(key)}


def check_python() -> Finding:
    version = ".".join(map(str, sys.version_info[:3]))
    return (OK if sys.version_info >= (3, 11) else PROBLEM), f"Python {version} (3.11 or newer needed)"


def check_node() -> Finding:
    program = shutil.which("node")
    if program is None:
        return NOTE, "Node.js not found. Needed only without Docker"
    version = subprocess.run(
        [program, "--version"], capture_output=True, text=True, check=False
    ).stdout.strip()
    numbers = [int(part) if part.isdigit() else 0 for part in version.lstrip("v").split(".")[:3]]
    # What the locked packages ask for: 22 from 22.22.2, 24 from 24.15, and 26 or newer.
    suits = [22, 22, 2] <= numbers < [23] or [24, 15] <= numbers < [25] or numbers >= [26]
    return (OK if suits else PROBLEM), f"Node.js {version} (22.22.2 or newer 22, 24.15 or newer 24, or 26)"


def check_disk(data_dir: Path) -> Finding:
    folder = next(path for path in (data_dir, *data_dir.parents) if path.exists())
    free = shutil.disk_usage(folder).free / 1e9
    return (
        OK if free > 5 else NOTE
    ), f"{free:.0f} GB free for documents (the two models need about 5 GB more)"


def check_writable(data_dir: Path) -> Finding:
    folder = next(path for path in (data_dir, *data_dir.parents) if path.exists())
    writable = os.access(folder, os.W_OK)
    return (OK if writable else PROBLEM), f"Data folder {data_dir}{'' if writable else ' cannot be written'}"


def check_port(name: str, port: str) -> Finding:
    if not port.isdigit() or not 0 < int(port) < 65536:
        return PROBLEM, f"{name} {port} is not a port number (1 to 65535)"
    with socket.socket() as probe:
        probe.settimeout(1)
        used = probe.connect_ex(("127.0.0.1", int(port))) == 0
    return (
        NOTE if used else OK
    ), f"{name} {port} is {'in use, perhaps by LocalMind itself' if used else 'free'}"


def check_ollama(env: dict[str, str]) -> list[Finding]:
    url = env["OLLAMA_BASE_URL"].rstrip("/")
    if not IN_CONTAINER:  # This name is known only to containers.
        url = url.replace("host.docker.internal", "localhost")
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with direct.open(f"{url}/api/tags", timeout=5) as response:
            installed = {model["name"] for model in json.load(response)["models"]}
    except (urllib.error.URLError, OSError, ValueError, KeyError):
        return [
            (PROBLEM, f"Ollama does not answer at {url}. Start it, or install it from https://ollama.com")
        ]
    wanted = [env["LLM_MODEL"]]
    if env["EMBEDDING_PROVIDER"] == "ollama":
        wanted.append(env["EMBEDDING_MODEL"])
    findings = [(OK, f"Ollama answers at {url}")]
    for model in wanted:
        present = bool({model, f"{model}:latest"} & installed)
        findings.append(
            (OK, f"Model {model}") if present else (PROBLEM, f"Model missing. Run: ollama pull {model}")
        )
    return findings


def check_ocr(env: dict[str, str]) -> Finding:
    found = shutil.which("tesseract") is not None
    if env["OCR_ENABLED"].lower() in ("1", "true", "yes", "on") and not found:
        return PROBLEM, "OCR_ENABLED is set, but Tesseract was not found"
    return (
        OK if found else NOTE
    ), f"Tesseract {'found' if found else 'not found. Needed only for scanned PDFs'}"


def check_network(env: dict[str, str]) -> Finding:
    try:
        ipaddress.ip_address(env["HOST"])
    except ValueError:
        return PROBLEM, f"HOST={env['HOST']}: Docker needs an address, such as 127.0.0.1"
    if env["HOST"] == "127.0.0.1":
        return OK, "Reachable from this computer only"
    return NOTE, f"HOST={env['HOST']}: everyone in the same network can open the sign-in page"


def main() -> int:
    env = read_env(ROOT / ".env")
    data_dir = (ROOT / env["DATA_DIR"]).resolve()
    if IN_CONTAINER:
        # Node.js, the ports and the address belong to the computer outside and cannot be judged from here.
        own = [(OK, "Settings from Docker Compose")]
    else:
        own = [
            (OK, "Settings from .env")
            if (ROOT / ".env").is_file()
            else (NOTE, "No .env file: defaults are used"),
            check_node(),
            check_port("Port", env["FRONTEND_PORT"]),
            check_port("Port", env["BACKEND_PORT"]),
            check_network(env),
        ]
    findings = [
        *own,
        check_python(),
        check_disk(data_dir),
        check_writable(data_dir),
        *check_ollama(env),
        check_ocr(env),
    ]
    for state, text in findings:
        print(f"{state} {text}")
    problems = sum(state == PROBLEM for state, _ in findings)
    print(f"\n{problems} problem{'s' if problems != 1 else ''} found." if problems else "\nReady.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
