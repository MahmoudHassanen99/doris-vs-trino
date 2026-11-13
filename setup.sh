#!/usr/bin/env bash
set -euo pipefail

echo "=== 1. Installing Python dependencies ==="
pip install -q boto3 pandas pyarrow numpy trino pymysql

echo "=== 2. Starting RustFS, Apache Doris, Trino, and ClickHouse ==="
docker compose up -d

echo "=== 3. Waiting for services to initialize (25s) ==="
sleep 25

echo "=== 4. Seeding 10M Parquet rows into RustFS S3 ==="
python3 scripts/01_seed_rustfs.py

echo "=== 5. Seeding 10M wide rows (22 cols) into ClickHouse ==="
docker exec -i poc-clickhouse clickhouse-client --password password123 --multiquery < scripts/02_seed_clickhouse.sql

echo "=== 6. Registering External Catalogs in Trino & Doris ==="
bash scripts/03_register_catalogs.sh

echo "=== Setup Complete! Run benchmarks via: ==="
echo "  python3 benchmarks/bench_01_cold_vs_hot.py"
echo "  python3 benchmarks/bench_02_5queries_s3.py"
echo "  python3 benchmarks/bench_03_federated_5q.py"
