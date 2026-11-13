import time
import trino
import pymysql
from utils import reset_and_wait, get_container_ip, get_ram_mb, doris_s3_orders_expr

reset_and_wait()
rustfs_ip = get_container_ip("poc-rustfs")

trino_sql = """
SELECT region, status, COUNT(*) AS cnt, ROUND(SUM(amount), 2) AS total_sales, ROUND(AVG(amount), 2) AS avg_order
FROM hive.sales_db.orders
WHERE amount > 100.0
GROUP BY region, status
ORDER BY total_sales DESC
"""

doris_sql = f"""
SELECT region, status, COUNT(*) AS cnt, ROUND(SUM(amount), 2) AS total_sales, ROUND(AVG(amount), 2) AS avg_order
FROM {doris_s3_orders_expr(rustfs_ip)}
WHERE amount > 100.0
GROUP BY region, status
ORDER BY total_sales DESC
"""

def evaluate(name, container, conn_fn, sql):
    idle_ram, _ = get_ram_mb(container)
    cur = conn_fn().cursor()

    t0 = time.perf_counter()
    cur.execute(sql)
    rows = cur.fetchall()
    cold_ms = (time.perf_counter() - t0) * 1000

    t1 = time.perf_counter()
    cur.execute(sql)
    rows = cur.fetchall()
    hot_ms = (time.perf_counter() - t1) * 1000

    _, peak_ram = get_ram_mb(container)
    print(f"{name:<17} | Cold: {cold_ms:>8.2f} ms | Hot: {hot_ms:>7.2f} ms | Idle RAM: {idle_ram:>6} MB | Peak RAM: {peak_ram:>6} MB | Rows: {len(rows)}")

print("\n" + "=" * 106)
print("BENCHMARK 01: COLD vs. HOT + RAM FOOTPRINT (10,000,000 Rows Parquet on RustFS)")
print("=" * 106)
evaluate("Trino (JVM)", "poc-trino", lambda: trino.dbapi.connect(host="127.0.0.1", port=8080, user="admin", catalog="hive", schema="sales_db"), trino_sql)
evaluate("Doris (C++ SIMD)", "poc-doris", lambda: pymysql.connect(host="127.0.0.1", port=9030, user="root", password="", autocommit=True), doris_sql)
print("=" * 106)
