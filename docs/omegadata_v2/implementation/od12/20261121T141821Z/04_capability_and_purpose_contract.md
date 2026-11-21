# Capability and purpose

StaticCapabilities accepts explicitly provisioned token digests and immutable server-side grants. Constant-time digest comparison and trusted clock enforce validity/expiry/revocation. Grants bind exact release IDs/profile versions/logical datasets, payload/export permissions and namespace/purpose. There is no default key; query purpose is forbidden. Release ID alone grants nothing.

Only NON_MARKET_CONTROL/NON_MARKET_TEST maps to OD11 CONTROL and OD10 AUDIT. Financial purposes refuse503 regardless of numerical confidence or release existence. Unknown/unauthorized object identities share404. Missing/invalid authentication returns401. Metadata-only scope cannot disclose observations or export payload. The explicit test token is not production credential provisioning. Universe filtering requires its separate dataset grant.
