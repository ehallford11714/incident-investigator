# Escalation review

Dry run · 7 input records · 8 verified · 0 quarantined lines.

Local draft. No notifications sent.

### P1 · Expected records absent from the destination

**Ingestion** · review

Occurrences · 2.

**Next step** · Compare extraction and load checkpoints. Replay only verified missing keys.

**Close when verified** · Confirm unique keys, full partition coverage and source-to-destination equality.

### P2 · Repeated record with identical values

**Ingestion** · review

Occurrences · 1. Example input lines · 7.

**Next step** · Collapse identical retries by the full key and check retry idempotence.

**Close when verified** · Confirm unique keys, full partition coverage and source-to-destination equality.

### P2 · Required value is null or blank

**Data quality** · review

Occurrences · 1. Fields · kwh. Example input lines · 1.

**Next step** · Recover the missing field from the source by key. Never substitute a measured zero.

**Close when verified** · Rerun the contract and verify all recovered fields against a trusted source.

### P2 · Columns differ from the contract

**Data quality** · review

Occurrences · 1. Fields · samples. Example input lines · 4.

**Next step** · Compare the producer version and field mapping. Review any new columns before release.

**Close when verified** · Rerun the contract and verify all recovered fields against a trusted source.

### P2 · Value violates its declared type

**Data quality** · review

Occurrences · 2. Fields · kwh, samples. Example input lines · 2, 3.

**Next step** · Check the producer schema. Accept a lossless numeric conversion only when the source agrees.

**Close when verified** · Rerun the contract and verify all recovered fields against a trusted source.
