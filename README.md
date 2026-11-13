# Apache Doris vs. Trino: Federated Lakehouse & Analytics Benchmark

A self-contained, reproducible benchmark lab evaluating **Apache Doris (`4.1.3` C++ Vectorized Engine)** against **Trino (`JVM`)** across **S3-compatible Object Storage (RustFS)** and **ClickHouse**.

---

## 1. The Story: Why Run This Benchmark?

Modern enterprise data platforms rely on **polyglot persistence**—keeping cold/historical lakehouse data on S3-compatible object storage (such as Apache Ozone or RustFS) while serving high-speed operational analytics from specialized OLAP stores like ClickHouse.

Traditionally, **Trino** acts as the federated SQL query layer across these engines. However, as query volume scales across BI dashboards, backend microservices, and low-latency **AI Agents / MCP (Model Context Protocol)** workflows, a JVM-based query engine hits structural bottlenecks:
* **JVM Warm-Up & JIT Overhead:** Cold queries and new SQL operator shapes trigger runtime bytecode compilation and heap allocation.
* **Memory Spikes & GC Pressure:** High-cardinality `GROUP BY`, `COUNT(DISTINCT)`, and window functions allocate millions of Java objects on the heap, risking Out-Of-Memory (OOM) kills under concurrency.
* **Protocol Latency Floor:** Trino's REST/HTTP polling loop introduces a ~300–400 ms coordination floor even on lightweight queries.

**The Hypothesis:** Replacing or augmenting the query layer with **Apache Doris**—a pure C++ SIMD vectorized engine communicating over the native MySQL binary wire protocol—will deliver **3×+ faster analytical execution** with a **flat, predictable memory footprint**, while unifying lakehouse federation, inverted log search, and AI/MCP serving into a single operational footprint.

---

## 2. Lab & Target Production Architecture

### Sandbox Benchmark Topology (Docker Compose)
To guarantee zero network footprint and 100% reproducibility, the entire test suite runs inside an isolated Docker network simulating an enterprise lakehouse stack:

```text
                  ┌──────────────────────────────────────────┐
                  │         Benchmark Runner (Python)        │
                  │  • cgroups v2 Exact RAM Telemetry        │
                  │  • Cold Restart & Cache Invalidation     │
                  └────────────┬────────────────┬────────────┘
                               │                │
         MySQL Binary (9030)   │                │   HTTP/REST API (8080)
                               ▼                ▼
                  ┌──────────────────┐    ┌──────────────────┐
                  │   Apache Doris   │    │      Trino       │
                  │  (All-in-One)    │    │   (Coordinator   │
                  │  FE (JVM) +      │    │    + Worker)     │
                  │  BE (C++ SIMD)   │    │   JVM Heap: 2GB  │
                  └────────┬─────────┘    └────────┬─────────┘
                           │                       │
            ┌──────────────┴───────────────────────┴──────────────┐
            │                                                     │
            ▼                                                     ▼
┌───────────────────────┐  ┌──────────────────────────────────────────┐
│   RustFS (S3 API)     │  │               ClickHouse                 │
│  • Port 9000 / 9001   │  │  • Port 8123 (JDBC / HTTP)               │
│  • 10 Parquet Files   │  │  • MergeTree Wide Table (22 Columns)     │
│  • 10,000,000 Rows    │  │  • 10,000,000 Customer Profiles          │
└───────────────────────┘  └──────────────────────────────────────────┘

```

### How This Maps to an Multi-Node On-Premise Cluster

In this single-container sandbox, Doris runs both its **Frontend (FE)** and **Backend (BE)** together (`all-in-one`). In an multi-node bare-metal deployment, Doris uses **Integrated Storage-Compute Mode** (requiring zero external dependencies like FoundationDB or ZooKeeper):

* **3 Nodes (FE + BE):** Run FE Master/Followers for Paxos-like metadata consensus alongside BE workers.
* **3 Nodes (Dedicated BE):** Run pure C++ Backend workers with **zero JVM overhead**, maximizing CPU and RAM for vectorized execution and local NVMe block caching over S3/Ozone.

---

## 3. Benchmark Results & Architectural Analysis

All tests were executed after a **full container restart** (`docker restart poc-trino poc-doris`) to wipe all JVM JIT caches, OS page caches, and BE block caches. Memory metrics were read directly from Linux `cgroups v2` (`memory.current` and `memory.peak`).

### Test A: Scaling Behavior (1M vs. 10M Parquet Rows on RustFS S3)

| Dataset Scale | Engine | True Cold Run | Hot (Cached) Run | Idle RAM | Peak RAM | Query RAM Spike ($\Delta$) |
| --- | --- | --- | --- | --- | --- | --- |
| **1M Rows** *(1 File)* | **Trino (JVM)** | 2,293.92 ms | 392.11 ms | 917.5 MB | 1,040.9 MB | +123.4 MB |
| **1M Rows** *(1 File)* | **Doris (C++ SIMD)** | **1,772.24 ms** | **178.10 ms** | 1,826.3 MB | 1,958.7 MB | +132.4 MB |
| **10M Rows** *(10 Files)* | **Trino (JVM)** | 4,487.38 ms | 870.02 ms | 1,041.0 MB | 1,670.9 MB | **+629.9 MB** |
| **10M Rows** *(10 Files)* | **Doris (C++ SIMD)** | **1,837.57 ms** | **678.23 ms** | 1,704.8 MB | 2,108.2 MB | **+403.4 MB** |

#### What These Numbers Mean:

1. **Flat Cold Scaling (`1.77s` → `1.84s`):** When data scaled 10× across 10 parallel Parquet files, Doris's cold latency increased by only **65 ms (+3.7%)**. Trino's cold latency nearly **doubled** (`2.29s` → `4.49s`) due to JVM split scheduling and JIT compilation across parallel Parquet decompression streams.
2. **2.2× Faster Hot Serving (`178 ms` vs. `392 ms`):** Once cached in Doris's local BE block cache, queries return over the binary MySQL wire protocol in under 180 ms. Trino cannot break below ~390 ms due to HTTP client polling overhead.
3. **36% Lower Execution Memory Spike (`+403 MB` vs. `+630 MB`):** While `poc-doris` carries a higher idle baseline because it packages two daemons (FE JVM + BE C++) in one container, the **actual memory required to process 10M rows** was **36% lower** in Doris (`+403.4 MB` vs. `+629.9 MB`).

---

### Test B: 5-Query Real-World Analytical Suite (10M Rows, Fresh Boot)

To eliminate single-query caching bias, 5 distinct SQL operator shapes were executed sequentially immediately after container restart:

| Query Pattern (10M Rows) | Trino (JVM) | Apache Doris (C++ SIMD) | Speedup |
| --- | --- | --- | --- |
| **Q1: Filtered Multi-Group Aggregation** *(Cold)* | 3,969.19 ms | **1,934.27 ms** | **2.05× faster** |
| **Q2: High-Cardinality `GROUP BY` + Top 20** *(49K keys)* | 2,040.10 ms | **458.18 ms** | **4.45× faster** |
| **Q3: Exact `COUNT(DISTINCT)**` | 4,132.08 ms | **419.40 ms** | **9.85× faster** |
| **Q4: Conditional `CASE WHEN` Pivot** | 952.39 ms | **549.94 ms** | **1.73× faster** |
| **Q5: Partitioned Window `RANK() OVER**` | 3,702.85 ms | **798.11 ms** | **4.64× faster** |
| **Total Suite Execution Time** | **14,796.60 ms** | **4,159.91 ms** | **3.56× faster** |
| **Total Query Memory Spike (Peak − Idle)** | **+1,213.2 MB** | **+405.1 MB** | **3.0× more memory-efficient** |

#### What These Numbers Mean:

* **9.85× Faster `COUNT(DISTINCT)` & ~4.5× Faster Complex Operators (Q2, Q3, Q5):** Even after Trino's JVM warmed up on Q1, every new operator shape forced Trino to generate bytecode and allocate large Java object hash maps—taking **4.13 seconds** for `COUNT(DISTINCT)` and **3.70 seconds** for `RANK() OVER`. Doris's pre-compiled C++ SIMD hash tables executed those exact same operators in **419 ms** and **798 ms**.
* **Flat Memory Curve Under Complex Operators:** Trino's RAM climbed continuously across the suite (`1,002 MB` → `2,216 MB`, spiking +509 MB on Q5 alone right against its 2 GB heap limit). Doris allocated its working buffer on Q1 (`2,300 MB`) and added **only 78 MB** across Q2–Q5 (`2,378 MB`), demonstrating predictable, OOM-resistant memory management.
* **Doris Won Despite a Metadata Handicap:** Trino queried a registered Hive catalog with cached schema metadata, whereas Doris queried raw S3 files via the `s3()` Table-Valued Function (listing and parsing file footers per query). Attaching an Iceberg/Hive catalog in Doris removes this overhead entirely.

---

### Test C: Cross-Engine Federated Joins (10M RustFS x 10M ClickHouse)

`benchmarks/bench_03_federated_5q.py` joins **10,000,000 RustFS Parquet orders** against a **10,000,000-row, 22-column wide `MergeTree` table in ClickHouse** (`analytics.customer_profiles`) across 5 federated patterns (filtered segment joins, multi-dimensional `COUNT(DISTINCT)`, fraud anomaly detection, LTV ratios, and `DENSE_RANK()` windowing).

*(Run `python3 benchmarks/bench_03_federated_5q.py` to record your environment's federated latency and predicate pushdown metrics.)*

---

## 4. Executive Summary

* **3.56× Overall Speedup:** Doris completed the 5-query analytical workload over 10M S3 rows in **4.16s** vs. Trino's **14.80s**, reaching up to **9.85× speedup** on distinct-count aggregations.
* **3× Lower Query Memory Overhead:** Doris consumed **+405 MB** to process the entire 10M-row analytical suite compared to Trino's **+1,213 MB** JVM heap surge.
* **Sub-Second Serving for BI & AI Agents:** Low-latency MySQL wire protocol execution (`178 ms` warm) paired with native inverted text indexes and MCP Server support makes Doris ideal for concurrent dashboards and autonomous LLM/agentic SQL workloads.

---

## 5. Repository Structure

```text
.
├── docker-compose.yml                    # RustFS, Apache Doris 4.1.3, Trino, ClickHouse
├── setup.sh                              # One-command environment bootstrap & data seeding
├── trino/
│   └── catalog/
│       ├── hive.properties               # File-based Hive metastore on RustFS S3
│       └── clickhouse.properties         # Trino ClickHouse JDBC connector
├── scripts/
│   ├── 01_seed_rustfs.py                 # Generates 10M Parquet rows (10 files) in RustFS
│   ├── 02_seed_clickhouse.sql            # Generates 10M rows (22-col wide table) in ClickHouse
│   └── 03_register_catalogs.sh           # Registers Trino Hive table & Doris ClickHouse catalog
└── benchmarks/
    ├── utils.py                          # Container restart, health checks & cgroups RAM reader
    ├── bench_01_cold_vs_hot.py           # True Cold vs. Hot latency & RAM footprint
    ├── bench_02_5queries_s3.py           # 5-query analytical suite on 10M RustFS rows
    └── bench_03_federated_5q.py          # 5 federated JOINs (10M RustFS x 10M ClickHouse)

```

---

## 6. How to Run

### Prerequisites

* Docker & Docker Compose
* Python 3.10+
* Recommended sizing: **4 vCPUs / 16 GB RAM** (e.g., GitHub Codespaces 4-core machine)

### Step 1: Bootstrap the Lab & Seed 20M Total Rows

```bash
chmod +x setup.sh scripts/03_register_catalogs.sh
./setup.sh

```

This automatically:

1. Installs Python dependencies (`boto3`, `pandas`, `pyarrow`, `numpy`, `trino`, `pymysql`).
2. Launches `poc-rustfs`, `poc-doris`, `poc-trino`, and `poc-clickhouse`.
3. Uploads **10,000,000 Parquet rows** (10 files) to `s3://warehouse/sales/orders/` in RustFS.
4. Inserts **10,000,000 wide records** (22 columns) into `analytics.customer_profiles` in ClickHouse.
5. Registers external catalogs in both Trino and Doris.

### Step 2: Execute the Benchmarks

```bash
# 1. Single-query Cold vs. Hot + cgroups RAM comparison
python3 benchmarks/bench_01_cold_vs_hot.py

# 2. 5-query analytical suite (GroupBy, High-Card, Count Distinct, Case Pivot, Window Rank)
python3 benchmarks/bench_02_5queries_s3.py

# 3. 5-query cross-engine federated JOINs (10M RustFS Parquet x 10M ClickHouse)
python3 benchmarks/bench_03_federated_5q.py

```

### Web Consoles & Endpoints

| Service | Port | Credentials | Purpose |
| --- | --- | --- | --- |
| **Apache Doris SQL** | `9030` | `root` / *(empty)* | MySQL-compatible query endpoint |
| **Apache Doris Web UI** | `8030` | `root` / *(empty)* | Query execution profiles, CPU/IO metrics & backend health |
| **Trino Web UI / API** | `8080` | `admin` | Stage/task execution breakdown & JVM heap metrics |
| **RustFS S3 API** | `9000` | `rustfsadmin` / `rustfsadmin` | S3-compatible object storage endpoint |
| **RustFS Console** | `9001` | `rustfsadmin` / `rustfsadmin` | Visual bucket and Parquet file browser |
| **ClickHouse HTTP** | `8123` | `default` / `password123` | OLAP source database endpoint |

---

## 7. Key Implementation Notes (Troubleshooting)

* **Doris 4.1 S3 Path-Style Routing:** Doris 4.x uses `"use_path_style" = "true"` (without the `s3.` prefix) paired with RustFS's container IPv4 address (`http://<ip>:9000`) to prevent virtual-hosted-style DNS errors (`UnknownHostException: warehouse.rustfs`).
* **ClickHouse JDBC Compatibility:** Doris's JDBC catalog uses the self-contained `clickhouse-jdbc-0.4.6-shaded.jar` with `?compress=0` appended to the JDBC URL to avoid HTTP compression header mismatches (`Magic is not correct - expect [-126] but got [-64]`).

```

```
