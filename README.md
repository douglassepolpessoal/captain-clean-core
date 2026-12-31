<p align="center">
  <img src="docs/logo.png" alt="Captain Clean Core" width="420">
</p>

> A version-aware SAP ADT MCP server. Connect Claude (or any MCP client) directly
> to your SAP system: it detects your SAP_BASIS release, applies the right ABAP
> syntax rules, and triages your custom code against Clean Core guidelines.

## 🦸 Why Captain Clean Core?
Moving to S/4HANA and don't know how far your custom code is from Clean Core?
Ask in plain language and get an initial triage in your own SAP system.

- 📊 **Scan a whole package:** prioritized report with scores and estimated effort
- 🔎 **Find successors:** official release data from SAP's repository
- 🧠 **Version-aware:** ABAP rules that match your SAP_BASIS
- 🔒 **Safe by default:** read-only, SSL verification on

## 📄 Sample report
Excerpt of a real `scan_package` run on `/DMO/FLIGHT_MANAGED`, from SAP's ABAP Flight Reference Scenario.
`(...)` marks omitted lines.

```markdown
# Clean Core Report - /DMO/FLIGHT_MANAGED

- Objects analyzed: 22
- Average score: 87/100
- Estimated effort: 105 h (heuristic)
- Unverified tables/CDS/classes: 12
- SAP standard includes excluded (LSVIM*): 0
- Not analyzed: 14
- SAP error messages: 0

## Prioritized backlog

| Object | Score | Hours | Executions |
|---|---|---|---|
| /DMO/BP_TRAVEL_M | 0 | 33 | - |
| /DMO/CL_DATA_GENERATOR_MANAGED | 0 | 48 | - |
| /DMO/TRAVEL_UPDATE_TASK//DMO/FLIGHT_BOOKSUPPL_C | 70 | 8 | - |
| /DMO/TRAVEL_UPDATE_TASK//DMO/FLIGHT_BOOKSUPPL_D | 70 | 8 | - |
| /DMO/TRAVEL_UPDATE_TASK//DMO/FLIGHT_BOOKSUPPL_U | 70 | 8 | - |
| /DMO/C_BOOKING_APPROVER_M | 100 | 0 | - |

(...)

## Findings

### /DMO/BP_TRAVEL_M
- **D** Direct write on standard table: Use released BAPI / RAP BO
- **D** Direct write on standard table: Use released BAPI / RAP BO
- **D** Direct write on standard table: Use released BAPI / RAP BO
- **C** Possibly unreleased function module: Check release state in Cloudification Repository
- **C** Possibly unreleased function module: Check release state in Cloudification Repository
- **C** Possibly unreleased function module: Check release state in Cloudification Repository
- **?** Not verified: /DMO/CUSTOMER: Not found in the Cloudification Repository; check the API State in ADT
- **?** Not verified: /DMO/AGENCY: Not found in the Cloudification Repository; check the API State in ADT
- **?** Not verified: /DMO/BOOKSUPPL_M: Not found in the Cloudification Repository; check the API State in ADT
- **?** Not verified: /DMO/CL_FLIGHT_AMDP: Not found in the Cloudification Repository; check the API State in ADT

(...)

### /DMO/TRAVEL_UPDATE_TASK//DMO/FLIGHT_BOOKSUPPL_C
- **D** Direct write on standard table: Use released BAPI / RAP BO

(...)
```

## ✨ Features
| Tool | What it does |
|---|---|
| `get_abap_rules` | Detects SAP_BASIS and returns allowed ABAP syntax + Clean Core rules |
| `check_clean_core` | Static analysis of a code snippet with levels A/B/C/D and a 0–100 score |
| `scan_package` | Scans a whole package and writes a prioritized report (English or Portuguese) |
| `official_successor` | Release state and successors from SAP's Cloudification Repository (tables, CDS, functions/BAPIs, classes, BDEFs and all other types) |
| `suggest_successor` | Quick CDS successor for classic tables (BSEG, MARD, VBAK…) |
| `find_released_api` | Released CDS / RAP BOs for a business need |
| `list_package_objects` | Lists the objects of a package |
| `read_source` | Reads the source of a program, CDS view, class or interface |
| `validate_code` | SAP syntax check of a program without saving |
| `create_program` / `write_source` / `activate_object` | Create, save and activate programs |

🔒 **Safe by default:** read-only ON (`SAP_READONLY=true`) and SSL verification ON (`SAP_VERIFY_SSL=true`).
To enable writes on a DEV system, set `SAP_READONLY=false`.
For self-signed certificates (sandbox only), set `SAP_VERIFY_SSL=false`.

## 🚀 Quick start
```bash
pip install -r requirements.txt
claude mcp add captain-clean-core -s user \
  -e SAP_URL=https://host:44300 -e SAP_CLIENT=100 \
  -e SAP_USER=USER -e SAP_PASS=PASS -e SAP_READONLY=true \
  -- python /path/to/cc_scan.py
claude mcp list
```

**Windows (cmd):**
```bat
claude mcp add captain-clean-core -s user -e SAP_URL=https://host:44300 -e SAP_CLIENT=100 -e SAP_USER=USER -e SAP_PASS=PASS -e SAP_READONLY=true -- python C:\projetos\captain-clean-core\cc_scan.py
```

## 💬 Example prompts
- `Call get_abap_rules`
- `Scan package ZMY_PACKAGE`
- `Scan package ZMY_PACKAGE in Portuguese`
- `Read the source of CDS view ZMY_CDS`
- `What is the official successor of BSEG?`
- `What is the official successor of BAPI_PO_CREATE1?`
- `Fix the findings, validate, write back and activate` *(requires `SAP_READONLY=false`)*

## 📖 Read source
`read_source(program, object_type="PROG")`

- **`program`:** the object name. For a CDS view, use the name of its DDL source.
- **`object_type` (optional):** `PROG` (default), `CDS`, `CLAS` or `INTF`. The types returned by `list_package_objects`, e.g. `DDLS/DF`, also work.
- **Classes:** local definitions, implementations and macros are included; test classes are not.

## 🔎 Official successor
`official_successor(name, object_type="")`

- **`name`:** the object name as used in code, e.g. `BSEG` or `BAPI_PO_CREATE1`.
- **`object_type` (optional):** the repository type, e.g. `TABL`, `CDS_STOB`, `FUNC`, `CLAS`, `INTF` or `BDEF`. Use it when the same name exists in several types, e.g. `I_PURCHASEORDERTP_2` with `BDEF`.
- **Without `object_type`:** one match is returned and the remaining types are listed in `other_types`.

## 📊 Package scan
`scan_package(package, usage_csv="", language="en")`

- **Object types:** programs, includes, classes, interfaces, CDS views and function groups.
- **Report:** saved as `cleancore_<package>.md` in the project folder (next to `cc_scan.py`), whatever folder the MCP server was started from. It is git-ignored, as it contains your object names.
- **Score:** starts at 100 per object; each finding subtracts B = 5, C = 15, D = 30.
- **Effort:** B = 1 h, C = 3 h, D = 8 h per finding.
- **Official data:** tables, CDS, function modules and classes (`CL_*`, `CX_*`) are looked up in SAP's repository. Released function modules are not reported.
- **`?` level:** table, CDS or class not found in the repository. It does not change score or hours, so check it manually.
- **Usage priority (optional):** a `;`-separated CSV (`object;executions`), e.g. from SCMON.
- **Excluded:** SAP standard table maintenance includes (`LSVIM*`).

## ⚠️ Limitations
- This is an **initial triage**, not a replacement for SAP ATC.
- Detection is based on text patterns, so false positives and misses are possible.
- **Direct writes on internal tables:** `MODIFY x FROM y` and `DELETE x FROM y` look the same for database and internal tables. The scan decides by name, declaration and clauses, so an internal table that is declared in another object and does not follow the naming convention (`LT_`, `GT_`, `MT_`, `IT_`, `T_`) may be reported.
- **Direct writes on your own namespace:** only `Z*` and `Y*` tables are treated as custom. Tables in a registered namespace (e.g. `/ABC/TABLE`) are reported as standard tables.
- **Dynamic table names**, e.g. `UPDATE (lv_tab)`, are not detected.
- **A score of 100 does not mean "fully verified"**: it only means no scored check matched.
- Effort hours are a rough heuristic. Calibrate them for your team.
- `validate_code`, `create_program`, `write_source` and `activate_object` work only with executable programs (`PROG/P`), not classes, CDS views or function groups.
- `read_source` does not read function groups or DDIC objects (tables, structures, data elements).
- Subpackages are not scanned. DDIC and service objects are listed as not analyzed.
- Release data reflects **S/4HANA Cloud**. Validate suggestions for private cloud, on-premise or ECC.

## ✅ Requirements
- Python 3.10+
- SAP system with ADT enabled (SICF: `/sap/bc/adt`)
- User with `S_ADT_RES` and developer authorizations
- Internet access to GitHub (to download the Cloudification Repository)

## 🧪 Tests
```bash
pip install pytest
pytest
```

## ⚖️ Disclaimer
Community project, **not affiliated with or endorsed by SAP SE**.
Captain Clean Core is an original community mascot. SAP and ABAP are trademarks of SAP SE.
Use only on DEV/sandbox systems with permission. Always confirm release states in ADT or the
[Cloudification Repository](https://github.com/SAP/abap-atc-cr-cv-s4hc).

## 👤 Author
**Douglas Lopes** – SAP Solutions Architect | ABAP Cloud, Clean Core & SAP BTP | AI-Driven SAP Solutions · [LinkedIn](https://www.linkedin.com/in/douglas-lopes-167236)

## 📄 License
MIT