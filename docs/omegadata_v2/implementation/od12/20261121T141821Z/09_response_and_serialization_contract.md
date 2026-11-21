# Typed consumer response

ConsumerPage preserves API/release/profile/manifest/dataset/schema, financial/access/decision dates, bases, purpose, records, exclusions/summary, provenance, coverage, pagination and false financial eligibility. NumericValue labels DECIMAL/RATIONAL/NULL with decimal strings and exact rational terms. Literal0,1.2500 and unavailable-null are independently asserted; leading-zero identifiers stay strings. No Pandas float conversion.

Dates remain dates and aware timestamps encode ISO8601 UTC. Hard blocks remain explicit even on HTTP200. Source artifact/record references are opaque IDs, never filesystem paths. Unsafe reason labels or malformed disclosed references cause generic refusal, not exception/input echo. Arrow exports retain exact string decimals and nested lineage. Successful control serialization confers no financial eligibility.
