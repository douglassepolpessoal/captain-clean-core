from pathlib import Path
from types import SimpleNamespace as R
import pytest
import cc_scan as c
import sap_mcp as s

PROJECT_DIR = c.REPORT_DIR  # valor real, antes do monkeypatch
INFO = {
    "MARA": {"state": "notToBeReleased", "successors": [{"tadirObjName": "I_PRODUCT"}]},
    "I_PRODUCT": {"state": "released"},
}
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
    assert "Unverified tables/CDS: 1" in result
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
    for _, _, issue, fix in s.CHECKS:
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


def test_release_info_indexes_cds(monkeypatch):
    monkeypatch.undo()
    data = {"objectReleaseInfo": [
        {"tadirObject": "TABL", "tadirObjName": "MARA", "objectType": "TABL", "objectKey": "MARA"},
        {"tadirObject": "DDLS", "tadirObjName": "FILE", "objectType": "CDS_STOB", "objectKey": "I_X"},
        {"tadirObject": "CLAS", "tadirObjName": "CL_X", "objectType": "CLAS", "objectKey": "CL_X"}]}
    monkeypatch.setattr(c.requests, "get",
                        lambda *a, **k: R(raise_for_status=lambda: None, json=lambda: data))
    c._release_info.cache_clear()
    try:
        assert set(c._release_info()) == {"MARA", "I_X"}
    finally:
        c._release_info.cache_clear()
