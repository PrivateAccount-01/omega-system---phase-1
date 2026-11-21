# Revocation and exact rollback

Revocation records exact release, reason/evidence, authority and time without deleting historical bytes. Current resolver refuses revoked releases. An unpublished candidate cannot be revoked as an approved release. A historical manifest is not sufficient authority to republish.

Rollback requires an exact previously published target, matching purpose-bound authority, current manifest/file verification, unrevoked state, re-evaluated current requirements, expected current selector and non-backdated operation. It creates append-only operation/selection/rollback records. Rejected targets remain intact. Current critical source-rights facts block rollback even when old bytes are intact. Independent-process rollback versus successor promotion is serialized by the expected selector transaction. No actual financial rollback occurred.
