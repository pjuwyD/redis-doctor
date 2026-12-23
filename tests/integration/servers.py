"""Start throwaway Redis-compatible servers in Docker."""

from __future__ import annotations

import random
import socket
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

LABEL = "redis-doctor-test"

IMAGES = {
    "redis-6.2": "redis:6.2-alpine",
    "redis-7": "redis:7-alpine",
    "redis-8": "redis:8-alpine",
    "valkey-8": "valkey/valkey:8-alpine",
    "dragonfly": "docker.dragonflydb.io/dragonflydb/dragonfly:latest",
}


def docker(*args: str, stdin: bytes | None = None) -> str:
    proc = subprocess.run(["docker", *args], input=stdin, capture_output=True)
    if proc.returncode:
        raise RuntimeError(f"docker {args[0]} failed: {proc.stderr.decode()}")
    return proc.stdout.decode()


def wait_for(check: Callable[[], object], what: str, timeout: float = 60) -> None:
    """Poll until check() is truthy. Errors count as "not yet"."""
    deadline = time.monotonic() + timeout
    last: object = None
    while time.monotonic() < deadline:
        try:
            last = check()
            if last:
                return
        except Exception as e:
            last = e
        time.sleep(0.2)
    raise TimeoutError(f"{what} not ready after {timeout:.0f}s, last result: {last!r}")


def free_ports(count: int) -> list[int]:
    """Ports below 32768, so a cluster bus port (+10000) stays valid."""
    ports: list[int] = []
    while len(ports) < count:
        port = random.randint(20000, 32000)
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        if port not in ports:
            ports.append(port)
    return ports


class Box:
    """A container that runs the processes a test starts in it.

    Ports are the same inside and outside, because cluster nodes and Sentinels
    announce their own address and redis-doctor connects to it from the host.
    """

    def __init__(self, name: str, ports: list[int]):
        self.name = name
        self.ports = ports

    def sh(self, script: str) -> str:
        return docker("exec", "-i", self.name, "sh", "-e", stdin=script.encode())

    def write(self, path: str, data: bytes) -> None:
        docker("exec", "-i", self.name, "sh", "-c", f"cat > {path}", stdin=data)


@contextmanager
def box(image: str, port_count: int) -> Iterator[Box]:
    ports = free_ports(port_count)
    name = f"{LABEL}-{uuid.uuid4().hex[:8]}"
    publish = [arg for p in ports for arg in ("-p", f"127.0.0.1:{p}:{p}")]
    try:
        docker(
            *("run", "-d", "--name", name, "--label", LABEL, "--init", *publish),
            *("--entrypoint", "sleep", image, "3600"),
        )
        yield Box(name, ports)
    finally:
        subprocess.run(["docker", "rm", "-fv", name], capture_output=True)


@contextmanager
def server(kind: str) -> Iterator[int]:
    """One server of the given kind with its default command. Yields the port."""
    name = f"{LABEL}-{uuid.uuid4().hex[:8]}"
    options, args = [], []
    if kind == "dragonfly":
        options = ["--ulimit", "memlock=-1"]
        args = ["dragonfly", "--logtostderr", "--proactor_threads=2", "--maxmemory=512mb"]
    try:
        docker(
            *("run", "-d", "--name", name, "--label", LABEL, "-p", "127.0.0.1::6379"),
            *(*options, IMAGES[kind], *args),
        )
        yield int(docker("port", name, "6379/tcp").splitlines()[0].rpartition(":")[2])
    finally:
        subprocess.run(["docker", "rm", "-fv", name], capture_output=True)
