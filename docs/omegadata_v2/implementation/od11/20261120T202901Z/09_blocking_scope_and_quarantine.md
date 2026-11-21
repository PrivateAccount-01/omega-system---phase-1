# Scope and quarantine

BlockScope preserves RECORD, FORWARD_SERIES, INSTRUMENT and RELEASE, exact identities and half-open affected intervals. Scope is retained in check/evaluation/manifest evidence; a series block is not assumed to affect only future dates independently of adjustment semantics.

No silently reduced profile is admitted. Policy maximum/exclusion scope checks refuse unauthorized subsets. The supported strict implementation additionally refuses any proposed reduced candidate lacking independently reconciled reduced-scope coverage; no automatic exclusion/repair or source payload quarantine occurs. Current accepted control policies permit zero exclusions. A denied payload is never copied under a quarantine label. Production partial-profile publication remains disabled.
