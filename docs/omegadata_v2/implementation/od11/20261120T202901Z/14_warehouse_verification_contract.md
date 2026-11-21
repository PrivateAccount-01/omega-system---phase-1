# Warehouse receipt boundary

Policies declare REQUIRED, OPTIONAL or NOT_APPLICABLE. Receipts bind exact candidate/dataset versions/manifest digests, target/schema, expected/actual row accounting, sync time and integrity references. Wrong candidate, incomplete counts, old/future receipt and missing required sync refuse. A caller label VERIFIED remains COMPLETED_UNVERIFIED without independent warehouse proof.

Control profiles declare NOT_APPLICABLE. Actual production warehouse verification is BLOCKED_EXTERNAL, and the ClickHouse client was never instantiated. SQLite/filesystem/warehouse are not represented as one transaction. A successful network request or metadata insert alone cannot authorize publication.
