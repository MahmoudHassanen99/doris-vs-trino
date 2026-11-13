import subprocess
import time
import trino
import pymysql


def get_container_ip(name: str) -> str:
    return subprocess.check_output(
        ["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name]
    ).decode().strip()


def get_ram_mb(container: str):
    """Reads exact current and peak container RAM (in MB) from Linux cgroups v2."""
    try:
        curr = int(subprocess.check_output(["docker", "exec", container, "cat", "/sys/fs/cgroup/memory.current"]).decode().strip())
        peak = int(subprocess.check_output(["docker", "exec", container, "cat", "/sys/fs/cgroup/memory.peak"]).decode().strip())
        return round(curr / (1024 * 1024), 1), round(peak / (1024 * 1024), 1)
    except Exception:
        out = subprocess.check_output(
            ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container]
        ).decode().strip().split("/")[0].strip()
        return out, out


def reset_and_wait():
    """Restarts Trino and Doris to wipe JVM JIT and block caches, then blocks until healthy."""
    print("1. Restarting Trino and Doris containers to wipe all RAM & JIT caches...")
    subprocess.run(["docker", "restart", "poc-trino", "poc-doris"], stdout=subprocess.DEVNULL)

    print("2. Waiting for both engines to finish booting...")
    while True:
        try:
            c = trino.dbapi.connect(host="127.0.0.1", port=8080, user="admin", catalog="hive", schema="sales_db")
            cur = c.cursor()
            cur.execute("SELECT 1")
            cur.fetchall()
            break
        except Exception:
            time.sleep(1)

    while True:
        try:
            c = pymysql.connect(host="127.0.0.1", port=9030, user="root", password="", autocommit=True)
            cur = c.cursor()
            cur.execute("SHOW BACKENDS")
            backends = cur.fetchall()
            if backends and str(backends[0][9]).lower() == "true":
                break
        except Exception:
            pass
        time.sleep(1)


def doris_s3_orders_expr(rustfs_ip: str) -> str:
    """Returns Doris 4.1+ S3 TVF expression using IPv4 endpoint + use_path_style=true."""
    return f"""s3(
        "uri" = "s3://warehouse/sales/orders/*.parquet",
        "s3.endpoint" = "http://{rustfs_ip}:9000",
        "s3.access_key" = "rustfsadmin",
        "s3.secret_key" = "rustfsadmin",
        "s3.region" = "us-east-1",
        "use_path_style" = "true",
        "format" = "parquet"
    )"""
