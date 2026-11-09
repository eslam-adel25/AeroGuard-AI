# Phase 1 / Task 2D — Legacy Test Data Partition

**Status:** Complete. A verified Legacy development backup was partitioned into one Central PostgreSQL test database and one customer Local PostgreSQL test database. Source records and media were read only; no source rows, schema, or files were modified.

## Safety and source identity

- Source database: `aeroguard_db`; recorded Alembic revision: `005_restore_abandoned_bag`.
- Masked source fingerprint: `491f923575dc0bc0`.
- Backup: `D:\AeroGuardProtectedBackups\20261108T234001_fc9a54ba338e4b05a672c5821ccd7dcc\legacy_development_source.dump`
- Backup size: 1,175,390 bytes.
- SHA-256: `d3003e618e6f2c6ad38889f2bf22d560ed34488216c01538b738439f37e8355d`.
- The custom-format archive passed `pg_restore --list` before provisioning and again in the partition utility.
- Both target database names were confirmed absent before creation. The utility refuses to overwrite an existing target.
- The source inventory/import ran in a PostgreSQL `REPEATABLE READ READ ONLY` transaction. Target databases were created through the maintenance database, and Central/Local Alembic environments were run separately. Source revision and per-table row counts matched after the copy.
- No `.env` or production configuration was changed. Nothing was staged or committed.

## Ownership and partition decisions

Three cameras resolve to customer profile `2659ae7c-fa7b-4ce1-a95f-435165a12a29`:

| Cameras | Source assignment | Resolution |
|---|---|---|
| `c97659a4-a9de-4ee9-a6de-7c93257257aa`, `e5793596-a1ff-4dc9-a3f0-a32e87e16252` | Explicit profile matches the owning Admin’s unique profile | Copied |
| `f3ec0317-cf9d-46f0-a008-2bde7db80ff4` | Profile is null; its owner has exactly one primary profile, the same profile as the other cameras | Copied with that profile assigned in Local |

Detection ownership matched the camera owner for all 24,134 rows. Of those, 3,361 had null tenant IDs and were assigned the resolved camera profile in Local. All 709 AI events matched their camera ownership; 78 null tenant IDs were likewise assigned. No child-owner or non-null tenant conflicts were found. There were no restricted zones or tracking rows.

The Local identity projection contains only the owning Admin. Source `users.customer_profile_id` membership was null for every user, so other accounts were not inferred to be Local members. One report with an explicit profile and 45 reports with a null profile but an unambiguous owner-to-profile mapping were copied. One user setting for that projected user was copied. Two reports and seven user settings belonging to customers with no camera-backed Local target were quarantined, not guessed or redirected.

All eight profiles, eleven users, and four roles were retained in Central. The selected profile is active, has `all_features=true`, and has no explicit permission rows; its Local projection therefore contains the six application-defined feature entitlements, all allowed. The other seven profiles have no camera with an unambiguous owner-to-profile mapping and received no Local database.

## Targets and row validation

| Target | Contents | Validation |
|---|---|---|
| `aeroguard_central_test` | 4 roles; 11 users; 8 profiles; 0 feature-permission rows; 327 activity logs | All copied-table primary-key sets matched the source; hashes and counts are in the table manifest |
| `aeroguard_local_test_65a12a29` | 1 Local profile; 1 Local identity; 6 entitlements; 3 cameras; 24,134 detections; 709 AI events; 46 reports; 1 user setting; other surveillance tables empty | All projected primary-key sets matched; target FK constraints accepted the import |

The Central `email_verifications` and `refresh_tokens` tables remain present but empty. All 2 email-verification rows and 309 refresh-token rows were excluded; token/OTP values were never read into the partition plan or copied. Historical activity logs remain Central-only. No camera stream URLs were copied to Central; camera rows and their stream configuration exist only in the Local target.

## Schema and media

The source revision reports 005, but the live schema already contains tenant columns on users and surveillance tables. The importer compared all 15 source table column inventories with their destination schemas and refused unapproved differences. The only Central compatibility additions are nullable `rejection_message`, `rejected_at`, and `rejected_by_user_id`; all are null in the imported profiles.

The live source `cameras` table also had a nullable integer `crowd_density_threshold` column absent from the Legacy ORM history; all three source values were null. The Local schema preserves this field through follow-up Local revision `c9317d50a6e2`, leaving the Legacy migration history untouched.

All 683 non-empty AI-event screenshot references resolved to unique regular `.jpg` source files under the approved media directory. Content-addressed deduplication produced 677 Local files because six source paths had identical contents; all 683 event references remain represented. The unique target files total 138,551,042 bytes, and every copied file passed SHA-256 verification. All 683 non-null Local AI-event paths matched their event-to-file manifest entries; there were no missing files or path mismatches. The 26 AI events without screenshots remain valid events without media. The Central database has no media or camera table.

## Quarantine and manifests

Nine records were quarantined: two reports and seven user settings for customers without a camera-backed Local target. Their IDs and reasons are recorded in [quarantine.json](../../backend/partition_manifests/quarantine.json).

Machine-readable deliverables:

- [customer_to_target.json](../../backend/partition_manifests/customer_to_target.json) — customer profiles, target mapping, camera ownership decisions, and backup identity.
- [table_validation.json](../../backend/partition_manifests/table_validation.json) — source/target counts, primary-key-set hashes, schema comparison, and excluded token counts.
- [quarantine.json](../../backend/partition_manifests/quarantine.json) — quarantined record IDs and reasons.
- [media_manifest.json](../../backend/partition_manifests/media_manifest.json) — relative source paths, Local-relative destination paths, event IDs, sizes, and SHA-256 digests.

## Utility and verification

Reusable utility: [partition_test_data.py](../../backend/app/database/partition_test_data.py). It requires the expected Legacy database and revision, verifies the supplied backup checksum and archive, uses read-only source transactions, checks target collisions, enforces an explicit schema-compatibility allowlist, partitions by proven ownership, runs only the separate Central/Local migrations, validates IDs, and refuses to overwrite databases, media destinations, or manifests.

Run from `backend` with process-scoped source settings and a newly verified backup:

```powershell
$env:AEROGUARD_RUNTIME_PROFILE = "legacy"
$env:AEROGUARD_ALLOW_LEGACY_PROFILE = "1"
python -m app.database.partition_test_data `
  --backup "<verified-backup.dump>" `
  --backup-sha256 "<verified-sha256>" `
  --media-dir "<new-directory-outside-the-repository>" `
  --apply
```

Validation completed:

- `python -m pytest tests\test_partition_test_data.py tests\test_profile_alembic.py tests\test_orm_metadata_separation.py tests\test_runtime_orm_integration.py -q` — **34 passed, 10 pre-existing deprecation warnings**.
- Actual PostgreSQL import and per-table ID-set validation completed for both targets; post-copy Legacy counts and revision matched the source snapshot.

The databases and media are intentionally preserved. Rerunning the utility against these target names is expected to stop rather than overwrite them.
