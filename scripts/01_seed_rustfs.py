"""
Creates the 'warehouse' bucket in RustFS, uploads a 1,000,000-row Snappy Parquet file,
and duplicates it server-side 10x (orders_01.parquet .. orders_10.parquet = 10M rows).
"""
import io
import boto3
from botocore.client import Config
import pandas as pd
import numpy as np

s3 = boto3.client(
    "s3",
    endpoint_url="http://localhost:9000",
    aws_access_key_id="rustfsadmin",
    aws_secret_access_key="rustfsadmin",
    config=Config(signature_version="s3v4"),
    region_name="us-east-1",
)

bucket = "warehouse"
existing = [b["Name"] for b in s3.list_buckets().get("Buckets", [])]
if bucket not in existing:
    s3.create_bucket(Bucket=bucket)
    print(f"[RustFS] Created bucket: {bucket}")

print("[RustFS] Generating 1,000,000 base rows...")
n = 1_000_000
rng = np.random.default_rng(42)
df = pd.DataFrame({
    "order_id": np.arange(1, n + 1, dtype=np.int64),
    "customer_id": rng.integers(1, 50000, size=n, dtype=np.int32),
    "region": rng.choice(["CAIRO", "GIZA", "ALEX", "MANSOURA", "TANTA"], size=n),
    "status": rng.choice(["COMPLETED", "PENDING", "CANCELLED", "REFUNDED"], size=n),
    "amount": np.round(rng.uniform(15.0, 2500.0, size=n), 2),
})

buf = io.BytesIO()
df.to_parquet(buf, index=False, engine="pyarrow", compression="snappy")
buf.seek(0)

base_key = "sales/orders/base_orders.parquet"
s3.put_object(Bucket=bucket, Key=base_key, Body=buf.getvalue())

for i in range(1, 11):
    target_key = f"sales/orders/orders_{i:02d}.parquet"
    s3.copy_object(
        Bucket=bucket,
        CopySource={"Bucket": bucket, "Key": base_key},
        Key=target_key,
    )

s3.delete_object(Bucket=bucket, Key=base_key)
print("[RustFS] Seeded 10 Parquet files (10,000,000 total rows) in s3://warehouse/sales/orders/")
