from pathlib import Path
from types import SimpleNamespace as R
import pytest
import cc_scan as c
import sap_mcp as s

PROJECT_DIR = c.REPORT_DIR  # valor real, antes do monkeypatch


def entry(kind, name, state="released", successors=(), tadir=None, **extra):
    return {"objectType": kind, "objectKey": name, "tadirObjName": tadir or name, "state": state,
            "successors": [{"objectType": t, "objectKey": n, "tadirObjName": n}
                           for t, n in successors], **extra}


# Recorte da base oficial. Em funções, tadirObjName é o grupo ("2012" na BAPI_PO_CREATE1)
ENTRIES = [
    entry("TABL", "MARA", "notToBeReleased", [("CDS_STOB", "I_PRODUCT")]),
    entry("CDS_STOB", "I_PRODUCT", tadir="FILE"),
    entry("FUNC", "BAPI_PO_CREATE1", "notToBeReleased", [("BDEF", "I_PURCHASEORDERTP_2")], "2012"),
    entry("FUNC", "BAPI_CONVERSION_EXT2INT"),
    entry("BDEF", "I_PURCHASEORDERTP_2"),
    entry("CDS_STOB", "I_PURCHASEORDERTP_2"),
    entry("CLAS", "CL_AUNIT_ASSERT", "deprecated", [("CLAS", "CL_ABAP_UNIT_ASSERT")]),
    entry("CLAS", "CL_APJ_SCP_TOOLS", "deprecated", successorConceptName="Job Restart"),
    entry("CLAS", "CL_ABAP_RANDOM"),
]
INFO = {(e["objectType"], e["objectKey"]): e for e in ENTRIES}
PO_CREATE = "CALL FUNCTION 'BAPI_PO_CREATE1'\n  EXPORTING poheader = ls_header."
SOURCES = {
    "zown": "CALL FUNCTION 'POPUP_X'.\nSELECT * FROM mara INTO TABLE @lt.\n"
            "SELECT * FROM scarr INTO TABLE @lt.\nSELECT * FROM i_product INTO TABLE @lt.",
    "lzfgtop": "FUNCTION-POOL zfg.",
}


@pytest.fixture(autouse=True)
def release_info(monkeypatch):
    monkeypatch.setattr(c, "_release_info", lambda: INFO)


@pytest.fixture
def scan(monkeypatch, tmp_path):
    nodes = {
        "DEVC/K": [("PROG/P", "ZOWN"), ("FUGR/F", "ZFG"), ("PROG/P", "ZBROKEN"),
                   ("DTEL/DE", "ZELEM"), ("", " Fehler beim Laden des Knotens: ZX")],
        "FUGR/F": [("FUGR/I", "LSVIMF01"), ("FUGR/I", "LZFGTOP")],
    }

    def req(method, uri):
        assert "lsvim" not in uri
        src = next((v for k, v in SOURCES.items() if f"/{k}/" in uri), None)
        return R(ok=src is not None, text=src, status_code=200 if src else 500)

    monkeypatch.setattr(c, "_nodes", lambda kind, name: nodes[kind])
    monkeypatch.setattr(c, "_req", req)
    monkeypatch.setattr(c, "REPORT_DIR", tmp_path)

    def run(**kw):
        result = c.scan_package("$TMP", **kw)
        return result, (tmp_path / "cleancore__TMP.md").read_text(encoding="utf-8")
    return run


def unverified(source, **kw):
    return [f["issue"].split(": ")[1] for f in c._analyze(source, **kw) if f["level"] == "?"]


def test_report_english_by_default(scan):
    result, report = scan()
    assert "Objects analyzed: 2" in result
    assert "SAP standard includes excluded (LSVIM*): 1" in result
    assert "Average score: 85/100" in result  # (70 + 100) / 2: só os dois achados C pesam
    assert "Estimated effort: 6 h" in result
    assert "Unverified tables/CDS/classes: 1" in result
    assert "- **C** Access to table/CDS MARA: I_PRODUCT" in report
    assert "- **?** Not verified: SCARR" in report
    assert "LSVIMF01" not in report


def test_report_portuguese(scan):
    result, report = scan(language="PT")
    assert "Relatório salvo em" in result
    assert "- **C** Módulo de função possivelmente não liberado: Verifique o status" in report
    assert "- **?** Não verificada: SCARR: Não encontrada" in report
    for english in ("Possibly", "Check release", "Not analyzed", "Findings"):
        assert english not in report


def test_report_saved_in_project_folder(scan, monkeypatch, tmp_path):
    assert Path(c.__file__).resolve().parent == PROJECT_DIR
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    result, _ = scan()
    assert str(tmp_path / "cleancore__TMP.md") in result
    assert not list(other.iterdir())


def test_errors_separated_from_objects(scan):
    _, report = scan()
    skipped, errors = report.split("## Not analyzed")[1].split("## SAP error messages")
    assert "- DTEL/DE ZELEM" in skipped and "- PROG/P ZBROKEN (error: 500)" in skipped
    assert "Fehler" not in skipped
    assert errors.strip() == "- Fehler beim Laden des Knotens: ZX"


def test_invalid_language():
    with pytest.raises(ValueError, match="Unsupported language"):
        c.scan_package("$TMP", language="de")


def test_only_excluded_includes(monkeypatch):
    monkeypatch.setattr(c, "_nodes", lambda kind, name: [
        ("FUGR/F", "ZFG")] if kind == "DEVC/K" else [("FUGR/I", "LSVIMF01")])
    assert c.scan_package("$TMP").startswith("No objects analyzed.")


def test_translations_complete():
    assert c.TEXTS["en"].keys() == c.TEXTS["pt"].keys()
    for issue, fix in [check[2:] for check in s.CHECKS] + [s.DIRECT_WRITE[1:]]:
        assert issue in c.CHECKS_PT and fix in c.CHECKS_PT


@pytest.mark.parametrize("source, expected", [
    ("SELECT * FROM scarr AS a INNER JOIN sflight AS b ON a~x = b~x.", ["SCARR", "SFLIGHT"]),
    ("SELECT * FROM scarr. SELECT * FROM scarr.", ["SCARR"]),
    ("MODIFY ztab FROM ls_row.", []),
    ("WRITE 'select from texto'. \" select from comentario", []),
    ("* SELECT * FROM scarr.", []),
    ("SELECT * FROM @lt_itab AS x INTO TABLE @lt.", []),
])
def test_unverified_tables(source, expected):
    assert unverified(source) == expected


def test_unverified_tables_in_cds():
    source = ("define view entity ZV as select from scarr as a\n"
              "// join comentario\n  join sflight as b on a.x = b.x\n  join spfli as p on p.x = b.x")
    assert unverified(source, cds=True) == ["SCARR", "SFLIGHT", "SPFLI"]


def test_release_info_indexes_all_types(monkeypatch):
    monkeypatch.undo()
    data = {"objectReleaseInfo": ENTRIES}
    monkeypatch.setattr(c.requests, "get",
                        lambda *a, **k: R(raise_for_status=lambda: None, json=lambda: data))
    c._release_info.cache_clear()
    try:
        info = c._release_info()
        assert info == INFO and len(info) == len(ENTRIES)
        assert ("FUNC", "BAPI_PO_CREATE1") in info and ("FUNC", "2012") not in info
    finally:
        c._release_info.cache_clear()


def test_official_successor_bapi_po_create1():
    result = c.official_successor("bapi_po_create1")
    assert (result["objectType"], result["state"]) == ("FUNC", "notToBeReleased")
    assert [(s["objectType"], s["objectKey"]) for s in result["successors"]] == [
        ("BDEF", "I_PURCHASEORDERTP_2")]
    assert "other_types" not in result


def test_official_successor_name_in_several_types():
    result = c.official_successor("I_PURCHASEORDERTP_2")
    assert result["objectType"] == "CDS_STOB" and result["other_types"] == ["BDEF"]
    assert c.official_successor("I_PURCHASEORDERTP_2", "bdef")["objectType"] == "BDEF"
    assert c.official_successor("I_PURCHASEORDERTP_2", "CLAS") == {
        "info": "Not found in the official repository.", "other_types": ["CDS_STOB", "BDEF"]}
    assert c.official_successor("NOPE") == {"info": "Not found in the official repository."}
    assert "other_types" not in INFO["CDS_STOB", "I_PURCHASEORDERTP_2"]  # o índice não é alterado


@pytest.mark.parametrize("language, issue", [
    ("en", "Unreleased function module BAPI_PO_CREATE1"),
    ("pt", "Módulo de função não liberado BAPI_PO_CREATE1"),
])
def test_analyze_bapi_po_create1(language, issue):
    assert c._analyze(PO_CREATE, language) == [
        {"line": 1, "level": "B", "issue": issue, "fix": "I_PURCHASEORDERTP_2 (BDEF)"}]


def test_report_bapi_po_create1(scan, monkeypatch):
    monkeypatch.setitem(SOURCES, "zown", PO_CREATE)
    _, report = scan()
    assert "| ZOWN | 95 | 1 | - |" in report
    assert "- **B** Unreleased function module BAPI_PO_CREATE1: I_PURCHASEORDERTP_2 (BDEF)" in report


def test_function_states():
    assert c._analyze("CALL FUNCTION 'BAPI_CONVERSION_EXT2INT'.") == []  # liberada
    assert [f["issue"] for f in c._analyze("CALL FUNCTION 'BAPI_X'.")] == ["Classic BAPI"]
    # duas chamadas na mesma linha: a liberada não esconde a outra
    both = "CALL FUNCTION 'BAPI_CONVERSION_EXT2INT'. CALL FUNCTION 'BAPI_PO_CREATE1'."
    assert [f["fix"] for f in c._analyze(both)] == ["I_PURCHASEORDERTP_2 (BDEF)"]


@pytest.mark.parametrize("source, expected", [
    ("cl_aunit_assert=>fail( ). cl_aunit_assert=>fail( ).",
     [("C", "Use of class CL_AUNIT_ASSERT", "CL_ABAP_UNIT_ASSERT")]),
    ("NEW cl_apj_scp_tools( ).", [("C", "Use of class CL_APJ_SCP_TOOLS", "Job Restart")]),
    ("DATA lo TYPE REF TO cl_abap_random.", []),
    ("CLASS cl_local DEFINITION.\nENDCLASS.\nNEW cl_local( ).", []),
    ("ls-cl_x = lo->cl_y. WRITE 'cl_z'. \" cl_w", []),
])
def test_classes(source, expected):
    assert [(f["level"], f["issue"], f["fix"]) for f in c._analyze(source)] == expected


@pytest.mark.parametrize("source, expected", [
    ("DATA lo TYPE REF TO cl_gui_alv_grid.", ["CL_GUI_ALV_GRID"]),
    ("CLASS cl_gui_x DEFINITION LOAD.", ["CL_GUI_X"]),
    ("CATCH /iwbep/cx_mgw INTO lx.", ["/IWBEP/CX_MGW"]),
])
def test_unverified_classes(source, expected):
    assert unverified(source) == expected
