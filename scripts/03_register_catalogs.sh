#!/usr/bin/env bash
set -euo pipefail

echo "[1/3] Registering external Parquet table in Trino..."
docker exec poc-trino trino --execute "
CREATE SCHEMA IF NOT EXISTS hive.sales_db;
CREATE TABLE IF NOT EXISTS hive.sales_db.orders (
    order_id BIGINT,
    customer_id INTEGER,
    region VARCHAR,
    status VARCHAR,
    amount DOUBLE
)
WITH (
    format = 'PARQUET',
    external_location = 's3://warehouse/sales/orders/'
);
"

echo "[2/3] Installing shaded ClickHouse JDBC driver (0.4.6) inside Doris..."
docker exec poc-doris bash -c "
mkdir -p /opt/apache-doris/jdbc_drivers && \
rm -f /opt/apache-doris/jdbc_drivers/*.jar && \
curl -fSL https://repo1.maven.org/maven2/com/clickhouse/clickhouse-jdbc/0.4.6/clickhouse-jdbc-0.4.6-shaded.jar \
  -o /opt/apache-doris/jdbc_drivers/clickhouse-jdbc-0.4.6-shaded.jar
"

echo "[3/3] Creating ClickHouse JDBC catalog in Doris (with compress=0)..."
python3 - << 'EOF'
import pymysql
conn = pymysql.connect(host="127.0.0.1", port=9030, user="root", password="", autocommit=True)
cur = conn.cursor()
cur.execute("DROP CATALOG IF EXISTS ch_catalog")
cur.execute("""
CREATE CATALOG ch_catalog PROPERTIES (
    'type' = 'jdbc',
    'user' = 'default',
    'password' = 'password123',
    'jdbc_url' = 'jdbc:clickhouse://clickhouse:8123/analytics?compress=0',
    'driver_url' = 'file:///opt/apache-doris/jdbc_drivers/clickhouse-jdbc-0.4.6-shaded.jar',
    'driver_class' = 'com.clickhouse.jdbc.ClickHouseDriver'
)
""")
cur.execute("SELECT COUNT(*) FROM ch_catalog.analytics.customer_profiles")
print(f"[Doris] Verified ch_catalog row count: {cur.fetchone()[0]:,}")
EOF
