import time
import trino
import pymysql
from utils import reset_and_wait, get_container_ip, get_ram_mb, doris_s3_orders_expr

reset_and_wait()
rustfs_ip = get_container_ip("poc-rustfs")

QUERIES = [
    ("FQ1: Filtered Seg Join", """
        SELECT c.segment, c.tier, o.status, COUNT(*) AS order_cnt, ROUND(SUM(o.amount), 2) AS revenue
        FROM {orders} o JOIN {cust} c ON o.customer_id = c.customer_id
        WHERE c.kyc_verified = 1 AND c.risk_score < 60.0 AND o.amount > 200.0
        GROUP BY c.segment, c.tier, o.status ORDER BY revenue DESC
    """),
    ("FQ2: Multi-Dim Distinct", """
        SELECT c.governorate, c.device_os, COUNT(DISTINCT o.customer_id) AS active_buyers,
               ROUND(AVG(c.credit_limit), 2) AS avg_credit, ROUND(SUM(o.amount), 2) AS total_spend
        FROM {orders} o JOIN {cust} c ON o.customer_id = c.customer_id
        WHERE c.is_active = 1 GROUP BY c.governorate, c.device_os ORDER BY total_spend DESC
    """),
    ("FQ3: High-Risk Anomaly", """
        SELECT c.occupation, c.phone_prefix, COUNT(*) AS risky_orders, ROUND(SUM(o.amount), 2) AS exposure
        FROM {orders} o JOIN {cust} c ON o.customer_id = c.customer_id
        WHERE o.status IN ('CANCELLED', 'REFUNDED') AND o.amount > 1500.0 AND c.risk_score > 75.0 AND c.support_tickets >= 5
        GROUP BY c.occupation, c.phone_prefix ORDER BY exposure DESC
    """),
    ("FQ4: LTV Spend Ratio Top25", """
        SELECT c.customer_id, c.full_name, c.segment, COUNT(*) AS orders,
               ROUND(SUM(o.amount), 2) AS period_spend,
               ROUND(SUM(o.amount) / MAX(c.lifetime_value), 4) AS spend_to_ltv_ratio
        FROM {orders} o JOIN {cust} c ON o.customer_id = c.customer_id
        WHERE c.segment IN ('ENTERPRISE', 'VIP')
        GROUP BY c.customer_id, c.full_name, c.segment ORDER BY period_spend DESC LIMIT 25
    """),
    ("FQ5: Federated Window", """
        SELECT tier, customer_id, full_name, total_spend FROM (
            SELECT c.tier, c.customer_id, c.full_name, ROUND(SUM(o.amount), 2) AS total_spend,
                   DENSE_RANK() OVER (PARTITION BY c.tier ORDER BY SUM(o.amount) DESC) AS rnk
            FROM {orders} o JOIN {cust} c ON o.customer_id = c.customer_id
            WHERE o.status = 'COMPLETED' AND c.kyc_verified = 1
            GROUP BY c.tier, c.customer_id, c.full_name
        ) t WHERE rnk <= 3 ORDER BY tier, rnk
    """),
]

def run_fed(name, container, conn_fn, orders_src, cust_src):
    idle_ram, _ = get_ram_mb(container)
    cur = conn_fn().cursor()
    times = []
    print(f"\n--- {name} (Idle RAM: {idle_ram} MB) ---")
    for label, tmpl in QUERIES:
        t0 = time.perf_counter()
        cur.execute(tmpl.format(orders=orders_src, cust=cust_src))
        rows = cur.fetchall()
        ms = (time.perf_counter() - t0) * 1000
        times.append(ms)
        curr_ram, _ = get_ram_mb(container)
        print(f"  {label:<24} | Time: {ms:>8.2f} ms | Rows: {len(rows):>2} | Curr RAM: {curr_ram:>6} MB")
    _, peak = get_ram_mb(container)
    print(f"  >> TOTAL FEDERATED TIME: {sum(times):>8.2f} ms | PEAK RAM: {peak:>6} MB")
    return sum(times)

print("\n" + "=" * 92)
print("BENCHMARK 03: FEDERATED JOIN SUITE (10M RustFS Parquet x 10M ClickHouse Wide Table)")
print("=" * 92)
t_tot = run_fed("Trino (JVM)", "poc-trino", lambda: trino.dbapi.connect(host="127.0.0.1", port=8080, user="admin", catalog="hive", schema="sales_db"), "hive.sales_db.orders", "clickhouse.analytics.customer_profiles")
d_tot = run_fed("Doris (C++ SIMD)", "poc-doris", lambda: pymysql.connect(host="127.0.0.1", port=9030, user="root", password="", autocommit=True), doris_s3_orders_expr(rustfs_ip), "ch_catalog.analytics.customer_profiles")
print(f"\nFEDERATED SUMMARY: Doris {d_tot:.2f} ms vs Trino {t_tot:.2f} ms ({t_tot/d_tot:.2f}x faster)")
