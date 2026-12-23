"""Replication, Sentinel and Cluster, each in one container."""

from __future__ import annotations

import pytest
import redis
import trustme

from .conftest import finding_ids
from .servers import IMAGES, box, wait_for

KINDS = ["redis-6.2", "redis-8", "valkey-8"]
SERVER = "redis-server --protected-mode no --requirepass pw --masterauth pw --daemonize yes"


@pytest.fixture(params=KINDS)
def image(request):
    return IMAGES[request.param]


def _replicated(b, master: int, replica: int) -> None:
    b.sh(f"""
        mkdir -p /tmp/m /tmp/r
        {SERVER} --port {master} --dir /tmp/m
        {SERVER} --port {replica} --dir /tmp/r --replicaof 127.0.0.1 {master}
    """)
    client = redis.Redis(port=replica, password="pw")
    wait_for(lambda: client.info("replication")["master_link_status"] == "up", "replica")


def test_replication(image, doctor):
    with box(image, 2) as b:
        master, replica = b.ports
        _replicated(b, master, replica)
        only = ["--only", "server,replication"]
        master_url, replica_url = (f"redis://:pw@localhost:{p}" for p in b.ports)

        report = doctor("analyze", master_url, *only, "--expect-role", "master")
        assert report["server"]["role"] == "master"
        assert report["server"]["connected_slaves"] == 1
        assert not {i for i in finding_ids(report) if i.startswith("replication.")}

        report = doctor("analyze", replica_url, *only, "--expect-role", "master")
        assert report["server"]["role"] == "slave"
        assert "server.role_unexpected" in finding_ids(report)
        assert "replication.link_down" not in finding_ids(report)

        b.sh(f"redis-cli -a pw -p {master} shutdown nosave || true")
        client = redis.Redis(port=replica, password="pw")
        wait_for(lambda: client.info("replication")["master_link_status"] == "down", "link down")
        assert "replication.link_down" in finding_ids(doctor("analyze", replica_url, *only))


def test_sentinel(image, doctor):
    with box(image, 5) as b:
        master, replica, *sentinels = b.ports
        _replicated(b, master, replica)
        for port in sentinels:
            conf = f"""port {port}
dir /tmp
protected-mode no
requirepass spw
sentinel monitor mymaster 127.0.0.1 {master} 2
sentinel auth-pass mymaster pw
sentinel down-after-milliseconds mymaster 1000
"""
            b.write(f"/tmp/s{port}.conf", conf.encode())
            b.sh(f"redis-server /tmp/s{port}.conf --sentinel --daemonize yes")
        nodes = [a for p in sentinels for a in ("--sentinel-node", f"127.0.0.1:{p}")]
        command = ["analyze-sentinel", "--master-name", "mymaster", *nodes, "--password"]

        def state(port):
            client = redis.Redis(port=port, password="spw", decode_responses=True)
            return client.sentinel_master("mymaster")

        def discovered():
            states = [state(p) for p in sentinels]
            return all(
                int(s["num-other-sentinels"]) == 2 and int(s["num-slaves"]) == 1 for s in states
            )

        wait_for(discovered, "sentinels")
        assert doctor(*command, "spw")["findings"] == []
        assert "no Sentinel answered" in doctor(*command, "wrong", exit_code=3)["error"]

        b.sh(f"redis-cli -a pw -p {replica} shutdown nosave || true")
        wait_for(
            lambda: "sentinel.unreachable_replica" in finding_ids(doctor(*command, "spw")),
            "replica marked down",
        )


@pytest.mark.parametrize("tls", [False, True], ids=["plain", "tls"])
def test_cluster(image, tls, doctor, tmp_path):
    with box(image, 6) as b:
        cli = "redis-cli -a pw"
        url, flags = f"redis://:pw@127.0.0.1:{b.ports[0]}", []
        if tls:
            ca = trustme.CA()
            cert = ca.issue_cert("127.0.0.1")
            ca.cert_pem.write_to_path(tmp_path / "ca.crt")
            b.write("/tmp/ca.crt", ca.cert_pem.bytes())
            b.write("/tmp/tls.crt", cert.cert_chain_pems[0].bytes())
            b.write("/tmp/tls.key", cert.private_key_pem.bytes())
            cli += " --tls --cacert /tmp/ca.crt"
            url = url.replace("redis:", "rediss:")
            flags = ["--tls-ca-cert", str(tmp_path / "ca.crt")]

        for port in b.ports:
            listen = f"--port {port}"
            if "redis:8" in image and not tls:
                # Redis 8 refuses to start with an open, unencrypted cluster bus.
                listen += " --cluster-bus-port-protected-mode no"
            if tls:
                listen = (
                    f"--port 0 --tls-port {port} --tls-cluster yes --tls-replication yes"
                    " --tls-auth-clients no --tls-ca-cert-file /tmp/ca.crt"
                    " --tls-cert-file /tmp/tls.crt --tls-key-file /tmp/tls.key"
                )
            b.sh(f"mkdir /tmp/{port}; {SERVER} {listen} --cluster-enabled yes --dir /tmp/{port}")
        for port in b.ports:
            wait_for(lambda p=port: "PONG" in b.sh(f"{cli} -p {p} ping"), "cluster node")
        addresses = " ".join(f"127.0.0.1:{p}" for p in b.ports)
        b.sh(f"{cli} --cluster create {addresses} --cluster-replicas 1 --cluster-yes")

        def analyze():
            return doctor("analyze-cluster", url, *flags)

        wait_for(lambda: not analyze()["findings"], "cluster without findings")
        nodes = analyze()["stats"]["cluster"]["nodes"]
        assert sorted(n["role"] for n in nodes) == ["master"] * 3 + ["slave"] * 3
        assert all(n["used_memory"] for n in nodes if n["role"] == "master")

        if tls:
            assert "ssl_ca_certs" in doctor("analyze-cluster", url, exit_code=3)["error"]

        b.sh(f"{cli} -p {b.ports[0]} cluster delslots $(seq 0 9)")
        assert "cluster.uncovered_slots" in finding_ids(analyze())
