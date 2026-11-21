# Confirmed dependency checks and fixes

Actual negative-first controls reproduced the date/profile release-ID collision and future-dated freshness acceptance. Both legacy APIs remain compatible; new immutable candidate/manifest digests and strict timestamp predicate replace them only through opt-in interfaces.

New tests then exposed five missing contracts: immutable logical profile version, cancellation enforcement, publication-time visibility, historical selector lookup and typed metadata-domain admission. Their frozen test source and actual five-failure run are retained. These were corrected in the new package.

A later one-failure run showed a green report could hide a pinned OPEN review. Evaluation now independently reads and hashes every supplied upstream proof; unresolved reviews and reprocessing without independent impact coverage block. Another one-failure run demonstrated backdated promotion could contradict selector history. Transactional chronology checks now refuse promotion/rollback earlier than the latest selector event.

Revision admission independently reads verified OD10 rows, selects the pinned knowledge interval, rejects duplicate active logical observations, validates parent/revision identity across bounded immutable ancestor versions and refuses unknown availability or incompatible schemas/bases. No OD05–OD10 application source was modified. Registered dependency edges alone remain insufficient to clear impact completeness.
