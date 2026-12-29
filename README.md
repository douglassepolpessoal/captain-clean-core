<p align="center">
  <img src="docs/logo.png" alt="Captain Clean Core" width="420">
</p>

<h1 align="center">Captain Clean Core</h1>
<p align="center"><i>Fighting legacy code, one object at a time.</i></p>

> A version-aware SAP ADT MCP server. Connect Claude (or any MCP client) directly
> to your SAP system: it detects your SAP_BASIS release, applies the right ABAP
> syntax rules, and checks your code against Clean Core guidelines.

## ✨ Features
| Tool | What it does |
|---|---|
| `get_abap_rules` | Detects SAP_BASIS and returns allowed ABAP syntax + Clean Core rules |
| `check_clean_core` | Static analysis with levels A/B/C/D and a 0–100 score |
| `suggest_successor` | Released CDS successor for classic tables (BSEG, MARD, VBAK…) |
| `find_released_api` | Released CDS / RAP BOs for a business need |
| `read_source` / `list_package_objects` | Explore the system |
| `validate_code` | SAP syntax check without saving |
| `create_program` / `write_source` / `activate_object` | Full dev cycle |

🔒 **Safe by default:** read-only ON (`SAP_READONLY=true`) and SSL verification ON (`SAP_VERIFY_SSL=true`).
To enable writes on a DEV system, set `SAP_READONLY=false`.
For self-signed certificates (sandbox only), set `SAP_VERIFY_SSL=false`.

## 🚀 Quick start
```bash
pip install -r requirements.txt
claude mcp add captain-clean-core -s user \
  -e SAP_URL=https://host:44300 -e SAP_CLIENT=100 \
  -e SAP_USER=USER -e SAP_PASS=PASS -e SAP_READONLY=true \
  -- python /path/to/sap_mcp.py
claude mcp list
```

**Windows (cmd):**
```bat
claude mcp add captain-clean-core -s user -e SAP_URL=https://host:44300 -e SAP_CLIENT=100 -e SAP_USER=USER -e SAP_PASS=PASS -e SAP_READONLY=true -- python C:\projetos\captain-clean-core\sap_mcp.py
```

## 💬 Example prompts
- `Call get_abap_rules`
- `Read ZMY_REPORT and run check_clean_core on it`
- `What is the successor of BSEG?`
- `Fix the findings, validate, write back and activate` *(requires `SAP_READONLY=false`)*

## ✅ Requirements
- Python 3.10+
- SAP system with ADT enabled (SICF: `/sap/bc/adt`)
- User with `S_ADT_RES` and developer authorizations

## ⚠️ Disclaimer
Community project, **not affiliated with or endorsed by SAP SE**.
Captain Clean Core is an original community mascot. SAP and ABAP are trademarks of SAP SE.
Use only on DEV/sandbox systems with permission. The Clean Core check is a
heuristic. Always confirm release states in ADT or the
[Cloudification Repository](https://github.com/SAP/abap-atc-cr-cv-s4hc).

## 👤 Author
**Douglas Lopes** – SAP Solutions Architect | ABAP Cloud, Clean Core & SAP BTP | AI-Driven SAP Solutions · [LinkedIn](https://www.linkedin.com/in/douglas-lopes-167236)

## 📄 License
MIT