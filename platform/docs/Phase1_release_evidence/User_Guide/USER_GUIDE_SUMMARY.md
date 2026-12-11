# Phase 1 v5.3.0 — User Guide Summary

## 1. Installation

```bash
unzip unit_testing_platform_phase1_v5.3.0.zip
cd unit_testing_platform
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 2. Running the Application

```bash
streamlit run app.py
```

## 3. Uploading & Analysing C/C++ Projects

1. Open the **Complexity Analysis** page.
2. Upload a `.zip` archive (or individual `.c`/`.cpp`/`.h`/`.hpp` files and optional `compile_commands.json`).
3. Review staged files, ambiguous header language assignments, and build configurations (or enter compiler flags).
4. Click **Run Complexity Analysis**.

## 4. Inspecting Function Metadata (10-Tab Function Inspector)

Select any analyzed function in the **Inspect Function** selector to view:
1. **Identity & Complexity** (File, Signature, Function ID, Clang USR, CCN, Status)
2. **Parameters & Return** (Parameter index, name, type, canonical type, qualifiers, default args, return type)
3. **Source & Provenance** (File SHA-256, declaration & body byte/line offsets)
4. **Source Body** (Exact original function body rendered safely via `st.code`)
5. **Branches & Conditions** (Condition text, origin, macro provenance, GNU case ranges, CCN status)
6. **Function Calls** (Callee name/USR, operation kind, dispatch kind, resolution status, target scope, definition presence)
7. **Variables** (Declarations, scopes, ownership, reads/writes/condition uses)
8. **Types** (Typedef/canonical chains, pointers/arrays, templates, base classes)
9. **Configurations** (Per-configuration metadata snapshots when multiple build configurations exist)
10. **Availability & Warnings** (Availability state & reasons across all metadata categories, warnings, notes)

## 5. Exporting Reports (JSON, Excel, CSV)

1. Open the **Export** tab and click **Prepare Reports**.
2. Download:
   - **JSON (`.json`)**: Canonical `schema_version = "1.0.0"` complete metadata export.
   - **Excel (`.xlsx`)**: Legacy summary/details/violations sheets plus 7 structured metadata sheets (`Function Metadata`, `Parameters`, `Branches and Conditions`, `Function Calls`, `Variable Dependencies`, `Type Dependencies`, `Source Bodies`).
   - **CSV (`.csv`)**: Backward-compatible columns with appended scalar + compact JSON metadata columns.
