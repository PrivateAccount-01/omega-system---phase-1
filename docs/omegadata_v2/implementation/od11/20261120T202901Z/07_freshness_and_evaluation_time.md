# Freshness and explicit time

Every evaluation/promotion/resolution has an explicit aware timestamp. Freshness requires generated_at <= evaluation_at and age <= the profile maximum, including exact boundaries. Malformed, naive, missing and future timestamps block. Candidate/profile/dataset/evidence bytes and knowledge scope must also match; a plausible timestamp alone cannot pass.

Historical selector queries use append-only timestamped selection history. Publication cannot appear before its actual event time. Promotion and rollback refuse backdating behind an already committed selector event. Historical replay evidence does not satisfy the live structural report category, and neither category substitutes for an authentic financial reference. No filesystem mtime or current-clock fallback is used.
