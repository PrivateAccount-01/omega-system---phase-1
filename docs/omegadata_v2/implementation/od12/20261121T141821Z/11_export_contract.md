# Read-only bounded export

JSON and Arrow IPC reuse the exact verified page and payload/export grant, followed by release recheck. VERIFIED_PAGE_ONLY receipt binds release/dataset/manifest/filter/cutoff/count/schema/format and body SHA256. No filesystem-path download, remote request, SQL engine or separate admission exists.

JSON retains decimal strings; Arrow explicitly uses string decimals/rational terms,date32,UTC timestamps,int64 ordinal,nested lineage and false eligibility. Default limits10,000rows/2MB plus OD10 ceilings; JSON preflight and final format size checks bound output. No unbounded streaming or temporary payload files. Export permission never overrides source rights. The full page/receipt retains exclusion accounting.
