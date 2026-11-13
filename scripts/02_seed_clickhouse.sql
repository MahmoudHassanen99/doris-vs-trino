-- Creates and populates a 10,000,000-row, 22-column wide dimension table in ClickHouse
CREATE DATABASE IF NOT EXISTS analytics;

DROP TABLE IF EXISTS analytics.customer_profiles;

CREATE TABLE analytics.customer_profiles (
    customer_id      Int32,
    full_name        String,
    email            String,
    phone_prefix     String,
    segment          LowCardinality(String),
    tier             LowCardinality(String),
    governorate      LowCardinality(String),
    city             String,
    occupation       String,
    device_os        LowCardinality(String),
    app_version      String,
    kyc_verified     UInt8,
    is_active        UInt8,
    risk_score       Float64,
    credit_limit     Decimal(12, 2),
    lifetime_value   Decimal(14, 2),
    avg_session_sec  UInt32,
    login_count_30d  UInt16,
    support_tickets  UInt8,
    preferred_lang   LowCardinality(String),
    signup_date      Date,
    last_seen_ts     DateTime
) ENGINE = MergeTree()
ORDER BY (customer_id, segment);

INSERT INTO analytics.customer_profiles
SELECT
    toInt32(number + 1) AS customer_id,
    concat('Customer_', toString(number + 1)) AS full_name,
    concat('user', toString(number + 1), '@telecom-eg.com') AS email,
    multiIf(number % 4 = 0, '010', number % 4 = 1, '011', number % 4 = 2, '012', '015') AS phone_prefix,
    multiIf(number % 5 = 0, 'ENTERPRISE', number % 5 = 1, 'VIP', number % 5 = 2, 'SME', 'CONSUMER') AS segment,
    multiIf(number % 4 = 0, 'PLATINUM', number % 4 = 1, 'GOLD', number % 4 = 2, 'SILVER', 'BRONZE') AS tier,
    multiIf(number % 5 = 0, 'CAIRO', number % 5 = 1, 'GIZA', number % 5 = 2, 'ALEX', number % 5 = 3, 'GHARBIA', 'DAKAHLIA') AS governorate,
    concat('District_', toString(number % 120)) AS city,
    multiIf(number % 4 = 0, 'Engineer', number % 4 = 1, 'Doctor', number % 4 = 2, 'Merchant', 'Analyst') AS occupation,
    multiIf(number % 3 = 0, 'Android', number % 3 = 1, 'iOS', 'Web') AS device_os,
    concat('v', toString((number % 5) + 1), '.', toString(number % 10)) AS app_version,
    toUInt8(number % 10 != 0) AS kyc_verified,
    toUInt8(number % 7 != 0) AS is_active,
    round((number % 1000) / 10.0, 2) AS risk_score,
    toDecimal64(1000 + (number % 50000), 2) AS credit_limit,
    toDecimal64(500 + (number % 250000) * 1.35, 2) AS lifetime_value,
    toUInt32(60 + (number % 1800)) AS avg_session_sec,
    toUInt16(number % 90) AS login_count_30d,
    toUInt8(number % 12) AS support_tickets,
    if(number % 3 = 0, 'EN', 'AR') AS preferred_lang,
    toDate('2022-01-01') + toIntervalDay(number % 1400) AS signup_date,
    toDateTime('2026-11-01 00:00:00') - toIntervalSecond(number % 2592000) AS last_seen_ts
FROM numbers(10000000);
