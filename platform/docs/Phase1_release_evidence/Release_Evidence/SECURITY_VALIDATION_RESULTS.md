# Security Validation Results — Phase 1 v5.3.0

## ZIP Extraction & Upload Security

1. **M-1 Duplicate / Colliding ZIP Paths**:
   - Duplicate member names, normalized path collisions, case-only collisions, and Unicode collisions are rejected cleanly while preserving the first valid member.
   - Verified by `tests/test_upload_security.py::test_m1_*` (4 regression tests).
2. **M-2 Cumulative Extraction Accounting**:
   - Failed CRC/corrupt members charge decompressed bytes actually read against the cumulative extraction budget (`UTP_MAX_EXTRACTED_MB`), stopping extraction and cleaning up partial/workspace files when exceeded.
   - Verified by `tests/test_upload_security.py::test_m2_*` (4 regression tests).
3. **Existing Upload-Security Protections**:
   - Path traversal, absolute paths, symlink entries, encrypted ZIPs, compression-ratio limits (`UTP_MAX_ZIP_RATIO`), member count limits, `compile_commands.json` streaming limits, and CSV/Excel formula-injection neutralization all verified in `tests/test_upload_security.py` and `tests/test_reports.py`.
4. **UI Code Escaping**:
   - Source bodies in the Function Inspector are rendered strictly via `st.code(...)` (no `unsafe_allow_html=True`).
