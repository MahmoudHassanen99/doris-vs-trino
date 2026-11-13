import time
import trino
import pymysql
from utils import reset_and_wait, get_container_ip, get_ram_mb, doris_s3_orders_expr

reset_and_wait()
rustfs_ip = get_container_ip("poc-rustfs")

QUERIES = [
    ("Q1: Filtered GroupBy", "SELECT region, status, COUNT(*) AS cnt, ROUND(SUM(amount), 2) AS total_sales FROM {src} WHERE amount > 100.0 GROUP BY region, status ORDER BY total_sales DESC"),
    ("Q2: High-Card Top 20", "SELECT customer_id, COUNT(*) AS orders, ROUND(SUM(amount), 2) AS spend FROM {src} GROUP BY customer_id ORDER BY spend DESC LIMIT 20"),
    ("Q3: Count Distinct", "SELECT region, COUNT(DISTINCT customer_id) AS unique_cust, COUNT(*) AS total_orders FROM {src} GROUP BY region ORDER BY unique_cust DESC"),
    ("Q4: CASE WHEN Pivot", "SELECT status, SUM(CASE WHEN amount < 500 THEN 1 ELSE 0 END) AS s, SUM(CASE WHEN amount >= 500 AND amount < 1500 THEN 1 ELSE 0 END) AS m, SUM(CASE WHEN amount >= 1500 THEN 1 ELSE 0 END) AS l FROM {src} GROUP BY status"),
    ("Q5: Window Rank Top3", "SELECT region, customer_id, total_spend FROM (SELECT region, customer_id, ROUND(SUM(amount), 2) AS total_spend, RANK() OVER (PARTITION BY region ORDER BY SUM(amount) DESC) AS rnk FROM {src} GROUP BY region, customer_id) t WHERE rnk <= 3 ORDER BY region, rnk"),
]

def run_suite(name, container, conn_fn, src):
    idle_ram, _ = get_ram_mb(container)
    cur = conn_fn().cursor()
    times = []
    print(f"\n--- {name} (Idle RAM: {idle_ram} MB) ---")
    for label, tmpl in QUERIES:
        t0 = time.perf_counter()
        cur.execute(tmpl.format(src=src))
        rows = cur.fetchall()
        ms = (time.perf_counter() - t0) * 1000
        times.append(ms)
        curr_ram, _ = get_ram_mb(container)
        print(f"  {label:<22} | Time: {ms:>8.2f} ms | Rows: {len(rows):>2} | Curr RAM: {curr_ram:>6} MB")
    _, peak = get_ram_mb(container)
    print(f"  >> TOTAL SUITE TIME: {sum(times):>8.2f} ms | PEAK RAM: {peak:>6} MB")
    return sum(times)

print("\n" + "=" * 86)
print("BENCHMARK 02: 5-QUERY ANALYTICAL SUITE (10,000,000 Rows Parquet on RustFS)")
print("=" * 86)
t_tot = run_suite("Trino (JVM)", "poc-trino", lambda: trino.dbapi.connect(host="127.0.0.1", port=8080, user="admin", catalog="hive", schema="sales_db"), "hive.sales_db.orders")
d_tot = run_suite("Doris (C++ SIMD)", "poc-doris", lambda: pymysql.connect(host="127.0.0.1", port=9030, user="root", password="", autocommit=True), doris_s3_orders_expr(rustfs_ip))
print(f"\nSUMMARY: Doris {d_tot:.2f} ms vs Trino {t_tot:.2f} ms ({t_tot/d_tot:.2f}x faster)")
