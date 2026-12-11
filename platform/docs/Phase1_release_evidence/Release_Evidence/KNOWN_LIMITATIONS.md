# Known Limitations — Phase 1 v5.3.0

1. **Interactive Live-Browser DOM Automation Not Completed**:
   - Real `Chrome/157.0.8103.78` launched with a temporary profile and remote debugging rendered `Unit Testing Platform` (`errors=0`, `hasSidebar=true`), while full interactive file-upload and export-click automation in live Chrome DOM was not scripted; end-to-end UI workflows are verified via Streamlit `AppTest` (`test_app_smoke.py`, `test_ui_flow.py`, `test_stage5_ui_exports.py`) and HTTP health/root checks.
2. **Excel 32,767-Character Cell Limit**:
   - Function source bodies exceeding Excel's 32,767-character cell limit are truncated in the `Source Bodies` worksheet with `Truncated = "Yes (see JSON export)"`; the canonical JSON export preserves the complete untruncated body.
3. **ROS2 `PYTHONPATH` Host Environment**:
   - Running `pytest` on this host requires `env -u PYTHONPATH` to prevent ROS2 Humble's `launch_testing` pytest plugin from failing on missing `lark`.
