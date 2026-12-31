"""
Captain Clean Core - Version-aware SAP ADT MCP Server
Fighting legacy code, one object at a time.
Author: Douglas Lopes
"""

import os
import re
import html
import base64
import xml.etree.ElementTree as ET
from urllib.parse import quote

import requests
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("captain-clean-core")

SAP_URL = os.getenv("SAP_URL", "").rstrip("/")
SAP_CLIENT = os.getenv("SAP_CLIENT", "100")
SAP_USER = os.getenv("SAP_USER", "")
SAP_PASS = os.getenv("SAP_PASS", "")
SAP_BASIS_FALLBACK = os.getenv("SAP_BASIS", "")
CLEAN_CORE = os.getenv("CLEAN_CORE", "true").lower() == "true"
READ_ONLY = os.getenv("SAP_READONLY", "true").lower() == "true"
VERIFY_SSL = os.getenv("SAP_VERIFY_SSL", "true").lower() == "true"

session = requests.Session()
session.auth = (SAP_USER, SAP_PASS)
session.verify = VERIFY_SSL
session.params = {"sap-client": SAP_CLIENT}
_csrf = {"token": None}

PATHS = {"PROG/P": "programs/programs", "PROG/I": "programs/includes",
         "CLAS/OC": "oo/classes", "INTF/OI": "oo/interfaces", "DDLS/DF": "ddic/ddl/sources"}
# Short names accepted by read_source, besides the ADT types in PATHS
SOURCE_TYPES = {"PROG": "PROG/P", "CLAS": "CLAS/OC", "INTF": "INTF/OI", "DDLS": "DDLS/DF", "CDS": "DDLS/DF"}


# ---------------- HTTP helpers ----------------
def _fetch_csrf() -> str:
    r = session.get(f"{SAP_URL}/sap/bc/adt/discovery",
                    headers={"X-CSRF-Token": "Fetch"}, timeout=30)
    r.raise_for_status()
    _csrf["token"] = r.headers.get("x-csrf-token")
    return _csrf["token"]


def _req(method: str, path: str, **kw) -> requests.Response:
    headers = kw.pop("headers", {})
    if method != "GET":
        headers["X-CSRF-Token"] = _csrf["token"] or _fetch_csrf()
    r = session.request(method, f"{SAP_URL}{path}", headers=headers, timeout=60, **kw)
    if r.status_code == 403 and method != "GET":  # token expired
        headers["X-CSRF-Token"] = _fetch_csrf()
        r = session.request(method, f"{SAP_URL}{path}", headers=headers, timeout=60, **kw)
    return r


def _guard_write():
    if READ_ONLY:
        raise PermissionError("Server is in READ-ONLY mode (SAP_READONLY=true). Write blocked.")


def _prog_uri(name: str) -> str:
    return f"/sap/bc/adt/programs/programs/{name.lower()}"


def _source_uris(kind: str, name: str) -> list:
    """Source URIs of an object type in PATHS. The first is the main source; a class also has
    local includes, which may not exist (404)."""
    base = f"/sap/bc/adt/{PATHS[kind]}/{quote(name.lower(), safe='')}"
    uris = [f"{base}/source/main"]
    if kind == "CLAS/OC":
        uris += [f"{base}/includes/{i}" for i in ("definitions", "implementations", "macros")]
    return uris


def _messages(xml: str) -> list:
    """Extract (type, text) from ADT check and activation responses."""
    out = []
    for el in ET.fromstring(xml.encode()).iter():
        if el.tag.split("}")[-1] not in ("checkMessage", "msg"):
            continue
        attrs = {k.split("}")[-1]: v for k, v in el.attrib.items()}
        text = attrs.get("shortText") or " ".join(t.strip() for t in el.itertext() if t.strip())
        out.append((attrs.get("type", "E"), text))
    return out


def _tree_nodes(content: bytes) -> list:
    """Extract (type, name, description) from an ADT nodestructure response.
    SAP returns an empty body for an unknown package, and error messages as nodes without type."""
    if not content.strip():
        return []
    return [(n.findtext("OBJECT_TYPE"), n.findtext("OBJECT_NAME"), n.findtext("DESCRIPTION") or "")
            for n in ET.fromstring(content).iter("SEU_ADT_REPOSITORY_OBJ_NODE")
            if n.findtext("OBJECT_NAME")]


# ---------------- Version detection ----------------
def _detect_basis() -> tuple:
    try:
        r = _req("GET", "/sap/bc/adt/system/components")
        if r.ok:
            m = re.search(r'SAP_BASIS.*?<atom:title>\s*(\d{3})', r.text, re.S) \
                or re.search(r'title="?SAP_BASIS"?[^>]*>.*?(\d{3})', r.text, re.S)
            if m:
                return m.group(1), "system"
    except Exception:
        pass
    return SAP_BASIS_FALLBACK or "unknown", "env fallback"


def _product() -> str:
    try:
        r = _req("GET", "/sap/bc/adt/system/components")
        if r.ok:
            return "S/4HANA" if "S4CORE" in r.text else "ECC / NetWeaver / other"
    except requests.RequestException:
        pass
    return "unknown"


def _rules_for(basis: str) -> dict:
    if not basis.isdigit():
        return {"sap_basis": "unknown",
                "warning": "Release not detected. Set SAP_BASIS or check /sap/bc/adt/system/components.",
                "clean_core": CLEAN_CORE}
    v = int(basis)
    forbidden = []
    if v < 740:
        forbidden += ["Inline declarations DATA(...)", "VALUE #( )", "NEW #( )",
                      "String templates |...|", "CORRESPONDING #( )"]
    if v < 754:
        forbidden += ["RAP (Behavior Definitions)"]
    return {
        "sap_basis": basis,
        "product": _product(),
        "forbidden_syntax": forbidden or ["None - modern ABAP fully supported"],
        "clean_core": CLEAN_CORE,
        "clean_core_forbidden": [
            "Native SQL (EXEC SQL / ADBC on standard tables)",
            "Kernel calls (CALL 'C...') and SYSTEM-CALL",
            "Modifications and implicit enhancements of SAP objects",
            "Direct INSERT/UPDATE/MODIFY/DELETE on SAP standard tables",
            "Unreleased function modules / classes (use released APIs - C1 contract)",
        ] if CLEAN_CORE else [],
        "naming": "Internal tables: LT_, GT_, MT_, IT_, T_",
        "released_api_reference": "https://github.com/SAP/abap-atc-cr-cv-s4hc",
    }


# ---------------- Clean Core knowledge base ----------------
SUCCESSORS = {
    "BSEG": "I_JournalEntryItem / I_OperationalAcctgDocItem",
    "BKPF": "I_JournalEntry",
    "MARD": "I_StockQuantityCurrentValue_2 / NSDM_DDL_MARD",
    "MSEG": "I_MaterialDocumentItem_2",
    "MKPF": "I_MaterialDocumentHeader_2",
    "VBAK": "I_SalesDocument / I_SalesOrder",
    "VBAP": "I_SalesDocumentItem / I_SalesOrderItem",
    "EKKO": "I_PurchaseOrderAPI01",
    "EKPO": "I_PurchaseOrderItemAPI01",
    "MARA": "I_Product",
    "KNA1": "I_Customer",
    "LFA1": "I_Supplier",
    "T001": "I_CompanyCode",
    "KONV": "PRCD_ELEMENTS / I_PricingElement",
}

RELEASED_APIS = {
    "purchase order": ["I_PurchaseOrderAPI01", "I_PurchaseOrderItemAPI01", "BAPI_PO_CREATE1 (classic)"],
    "sales order": ["I_SalesOrder", "I_SalesOrderItem", "RAP BO I_SalesOrderTP"],
    "material": ["I_Product", "I_ProductPlant", "RAP BO I_ProductTP_2"],
    "stock": ["I_StockQuantityCurrentValue_2", "I_MaterialStock_2"],
    "customer": ["I_Customer", "I_CustomerCompany", "I_BusinessPartner"],
    "supplier": ["I_Supplier", "I_SupplierCompany", "I_BusinessPartner"],
    "journal entry": ["I_JournalEntry", "I_JournalEntryItem", "RAP BO I_JournalEntryTP"],
    "business partner": ["I_BusinessPartner", "RAP BO I_BusinessPartnerTP_3"],
    "flight": ["/DMO/I_Flight (demo)", "/DMO/I_Travel_U (demo)"],
}

CHECKS = [
    (r"\bEXEC\s+SQL\b", "D", "Native SQL", "Use Open SQL / CDS"),
    (r"\bCALL\s+'[A-Z_]+'", "D", "Kernel call", "Use released class/API"),
    (r"\bSYSTEM-CALL\b", "D", "SYSTEM-CALL", "Remove"),
    (r"\bENHANCEMENT\b", "C", "Enhancement implementation", "Use released BAdI / key user extensibility"),
    (r"\bCALL\s+FUNCTION\s+'(?!BAPI_|Z|Y)[A-Z0-9_/]+'", "C", "Possibly unreleased function module",
     "Check release state in Cloudification Repository"),
    (r"\bCALL\s+FUNCTION\s+'BAPI_[A-Z0-9_]+'", "B", "Classic BAPI", "OK on-premise; prefer RAP BO / released API"),
]

# Direct writes are checked per statement, not per line: see _direct_writes
DIRECT_WRITE = ("D", "Direct write on standard table", "Use released BAPI / RAP BO")
_TABLE = r"(?P<table>(?:/\w+/)?[A-Z]\w*)(?=\s|$)"
_OPTIONS = r"(?:\s+(?:CLIENT\s+SPECIFIED|CONNECTION\s+\S+|USING\s+(?!KEY\b).+?))*"
WRITES = [re.compile(p, re.S) for p in (
    rf"\s*UPDATE\s+{_TABLE}{_OPTIONS}(?:\s+(?:SET|FROM)\b|\s*$)",
    rf"\s*(?:INSERT\s+INTO|DELETE\s+FROM)\s+{_TABLE}",
    rf"\s*INSERT\s+{_TABLE}{_OPTIONS}\s+FROM\b",
    rf"\s*(?P<ambiguous>MODIFY|DELETE)\s+{_TABLE}{_OPTIONS}\s+FROM\s+(?P<source>.*)",
)]
# Internal tables (by naming convention), customer tables and ABAP keywords
NOT_SAP_TABLE = re.compile(r"(?:LT_|GT_|MT_|IT_|T_|Z|Y)|(?:DATABASE|TABLE|MEMORY|SHARED|SCREEN)$")


def _code(source: str) -> str:
    """Uppercase ABAP source without comments and literals. Line numbers are kept."""
    return "\n".join("" if l.startswith("*") else
                     re.sub(r"""'(?:[^']|'')*'|`(?:[^`]|``)*`|\|(?:\\.|[^|\\])*\||".*""", " ", l)
                     for l in source.splitlines()).upper()


def _is_internal_table(match: re.Match, code: str) -> bool:
    """MODIFY/DELETE x FROM y is valid for database and internal tables: decide by the operands."""
    source = match["source"]
    if re.match(r"@|TABLE\s", source):  # só existe em ABAP SQL
        return False
    if re.search(r"\s(?:INDEX|TRANSPORTING|TO|WHERE|STEP|USING\s+KEY)\s", source):
        return True
    name = re.escape(match["table"])
    return bool(re.search(rf"(?<![\w/~>-]){name}\s+(?:TYPE|LIKE|STRUCTURE|OCCURS)\b"
                          rf"|\b(?:DATA|VALUE)\(\s*{name}\s*\)", code))


def _direct_writes(source: str) -> list:
    """Line numbers of the statements that write directly on SAP database tables."""
    code = _code(source)
    lines = []
    for stmt in re.finditer(r"[^.]+", code):
        text, start = stmt.group(), stmt.start()
        head, colon, tail = text.partition(":")
        # "DELETE FROM: a, b." são duas instruções com o mesmo início
        parts = [(head + " " + p.group(), start + p.start())
                 for p in re.finditer(r"[^,]+", tail)] if colon else [(text, start)]
        seen = set()
        for part, offset in parts:
            m = next(filter(None, (w.match(part) for w in WRITES)), None)
            if not m or m["table"] in seen or NOT_SAP_TABLE.match(m["table"]):
                continue
            if m.groupdict().get("ambiguous") and _is_internal_table(m, code):
                continue
            seen.add(m["table"])
            # nome antes dos dois-pontos ("UPDATE mara SET: ..."): posição relativa à instrução
            position = start + m.start("table") if m.start("table") < len(head) else offset + m.start("table")
            lines.append(code.count("\n", 0, position) + 1)
    return lines


# ---------------- Tools ----------------
@mcp.tool()
def get_abap_rules() -> dict:
    """Detect the SAP_BASIS release of the connected system and return the ABAP syntax
    and Clean Core rules allowed for it. ALWAYS call this before writing ABAP code."""
    basis, source = _detect_basis()
    rules = _rules_for(basis)
    rules["version_source"] = source
    return rules


@mcp.tool()
def read_source(program: str, object_type: str = "PROG") -> str:
    """Read the source code of an ABAP object from the SAP system.
    program: object name (program, CDS view, class or interface).
    object_type: PROG (default), CDS, CLAS or INTF; the types returned by list_package_objects,
    e.g. DDLS/DF, also work. For a CDS view, use the name of its DDL source.
    Classes include their local definitions, implementations and macros, but not test classes."""
    kind = object_type.strip().upper()
    kind = SOURCE_TYPES.get(kind, kind)
    if kind not in PATHS:
        raise ValueError(f"Unsupported object type '{object_type}'. Use: {', '.join([*SOURCE_TYPES, *PATHS])}.")
    parts = []
    for i, uri in enumerate(_source_uris(kind, program.strip())):
        r = _req("GET", uri)
        if i and r.status_code == 404:  # include local inexistente
            continue
        if not r.ok:
            return f"Error {r.status_code}: {r.text[:500]}"
        if i == 0:
            parts.append(r.text)
        elif r.text.strip():
            parts.append(f"* ----- {uri.rsplit('/', 1)[-1]} -----\n{r.text}")
    return "\n\n".join(parts)


@mcp.tool()
def list_package_objects(package: str) -> list:
    """List all objects (programs, classes, CDS, etc.) of an ABAP package, e.g. $TMP or ZPKG."""
    r = _req("POST", "/sap/bc/adt/repository/nodestructure",
             params={"parent_type": "DEVC/K", "parent_name": package.upper(),
                     "withShortDescriptions": "true"})
    if not r.ok:
        return [{"error": f"{r.status_code}: {r.text[:300]}"}]
    return [{"type": t, "name": n, "description": d} if t else {"error": n.strip()}
            for t, n, d in _tree_nodes(r.content) if t != "DEVC/K"]


@mcp.tool()
def validate_code(program: str, source: str) -> str:
    """Run the SAP syntax check on ABAP source code WITHOUT saving it."""
    uri = _prog_uri(program)
    b64 = base64.b64encode(source.encode("utf-8")).decode()
    body = f"""<?xml version="1.0" encoding="UTF-8"?>
<chkrun:checkObjectList xmlns:chkrun="http://www.sap.com/adt/checkrun" xmlns:adtcore="http://www.sap.com/adt/core">
  <chkrun:checkObject adtcore:uri="{uri}" chkrun:version="active">
    <chkrun:artifacts><chkrun:artifact chkrun:contentType="text/plain; charset=utf-8" chkrun:uri="{uri}/source/main">
      <chkrun:content>{b64}</chkrun:content>
    </chkrun:artifact></chkrun:artifacts>
  </chkrun:checkObject>
</chkrun:checkObjectList>"""
    r = _req("POST", "/sap/bc/adt/checkruns", params={"reporters": "abapCheckRun"},
             data=body.encode(), headers={"Content-Type": "application/vnd.sap.adt.checkobjects+xml"})
    if not r.ok:
        return f"Check NOT executed: {r.status_code}: {r.text[:300]}"
    if 'status="processed"' not in r.text:
        return f"Check NOT confirmed: {r.text[:500]}"
    msgs = _messages(r.text)
    return "\n".join(f"[{t}] {m}" for t, m in msgs) or "Syntax check OK - no errors."


@mcp.tool()
def check_clean_core(source: str) -> dict:
    """Static Clean Core analysis of ABAP code. Classifies each finding in SAP extensibility
    levels A (released) / B (classic API) / C (internal, unstable) / D (not recommended)
    and returns a score from 0 to 100."""
    findings = []
    lines = source.upper().splitlines()
    writes = _direct_writes(source)
    for i, line in enumerate(lines, 1):
        if line.strip().startswith("*") or line.strip().startswith('"'):
            continue
        for pattern, level, issue, fix in CHECKS:
            if re.search(pattern, line):
                findings.append({"line": i, "level": level, "issue": issue, "fix": fix})
        level, issue, fix = DIRECT_WRITE
        findings += [{"line": i, "level": level, "issue": issue, "fix": fix}] * writes.count(i)
        for tab, succ in SUCCESSORS.items():
            if re.search(rf"\b(FROM|JOIN)\s+{tab}\b", line):
                findings.append({"line": i, "level": "C", "issue": f"Direct access to table {tab}",
                                 "fix": f"Use released CDS: {succ}"})
    penalty = {"B": 5, "C": 15, "D": 30}
    score = max(0, 100 - sum(penalty[f["level"]] for f in findings))
    worst = max((f["level"] for f in findings), default="A")
    return {"score": score, "overall_level": worst, "findings": findings}


@mcp.tool()
def find_released_api(business_need: str) -> dict:
    """Find released (Clean Core compliant) CDS views / RAP BOs / APIs for a business need,
    e.g. 'read purchase order' or 'stock'."""
    need = business_need.lower()
    words = [w for w in re.findall(r"[a-z]+", need) if len(w) >= 4]
    hits = {k: v for k, v in RELEASED_APIS.items()
            if k in need or any(w in k.split() for w in words)}
    return {"matches": hits or "No local match.",
            "tip": "Confirm release state in ADT: object > Properties > API State, "
                   "or https://github.com/SAP/abap-atc-cr-cv-s4hc"}


@mcp.tool()
def suggest_successor(object_name: str) -> str:
    """Return the released successor for an obsolete/unreleased SAP table (e.g. BSEG, MARD, VBAK)."""
    succ = SUCCESSORS.get(object_name.upper())
    return f"{object_name.upper()} -> {succ}" if succ else \
        "Not in local base. Check the Cloudification Repository for successors."


@mcp.tool()
def create_program(program: str, description: str, package: str = "$TMP", transport: str = "") -> str:
    """Create a new ABAP report program in a package (default $TMP)."""
    _guard_write()
    body = f"""<?xml version="1.0" encoding="UTF-8"?>
<program:abapProgram xmlns:program="http://www.sap.com/adt/programs/programs"
  xmlns:adtcore="http://www.sap.com/adt/core" adtcore:description="{html.escape(description)}"
  adtcore:name="{program.upper()}" adtcore:type="PROG/P" adtcore:responsible="{SAP_USER.upper()}">
  <adtcore:packageRef adtcore:name="{package.upper()}"/>
</program:abapProgram>"""
    params = {"corrNr": transport} if transport else {}
    r = _req("POST", "/sap/bc/adt/programs/programs", params=params, data=body.encode(),
             headers={"Content-Type": "application/vnd.sap.adt.programs.programs.v2+xml"})
    return "Created." if r.ok else f"Error {r.status_code}: {r.text[:500]}"


@mcp.tool()
def write_source(program: str, source: str, transport: str = "") -> str:
    """Save ABAP source code to an existing program (lock -> write -> unlock). Does not activate."""
    _guard_write()
    uri = _prog_uri(program)
    stateful = {"X-sap-adt-sessiontype": "stateful"}
    lock = _req("POST", uri, params={"_action": "LOCK", "accessMode": "MODIFY"}, headers=dict(stateful))
    m = re.search(r"<LOCK_HANDLE>(.*?)</LOCK_HANDLE>", lock.text)
    if not m:
        return f"Lock failed {lock.status_code}: {lock.text[:300]}"
    handle = m.group(1)
    try:
        params = {"lockHandle": handle}
        if transport:
            params["corrNr"] = transport
        r = _req("PUT", f"{uri}/source/main", params=params, data=source.encode("utf-8"),
                 headers={**stateful, "Content-Type": "text/plain; charset=utf-8"})
        return "Saved (inactive)." if r.ok else f"Error {r.status_code}: {r.text[:500]}"
    finally:
        _req("POST", uri, params={"_action": "UNLOCK", "lockHandle": handle}, headers=dict(stateful))


@mcp.tool()
def activate_object(program: str) -> str:
    """Activate an ABAP program in the SAP system."""
    _guard_write()
    body = f"""<?xml version="1.0" encoding="UTF-8"?>
<adtcore:objectReferences xmlns:adtcore="http://www.sap.com/adt/core">
  <adtcore:objectReference adtcore:uri="{_prog_uri(program)}" adtcore:name="{program.upper()}"/>
</adtcore:objectReferences>"""
    r = _req("POST", "/sap/bc/adt/activation",
             params={"method": "activate", "preauditRequested": "true"}, data=body.encode(),
             headers={"Content-Type": "application/xml"})
    if not r.ok:
        return f"Error {r.status_code}: {r.text[:500]}"
    errs = [m for t, m in _messages(r.text) if t in ("E", "A", "X")] if r.text.strip() else []
    if errs or "inactiveObjects" in r.text:
        return f"NOT activated: {errs or r.text[:500]}"
    check = _req("GET", "/sap/bc/adt/activation/inactiveobjects")
    if not check.ok:
        return "Activation sent, but could not be verified."
    still = _prog_uri(program) in check.text.lower()
    return "NOT activated: object still inactive." if still else "Activated."


if __name__ == "__main__":
    mcp.run()
