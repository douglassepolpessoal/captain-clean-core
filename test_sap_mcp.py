from types import SimpleNamespace as R
import pytest
import cc_scan as c
import sap_mcp as s

ADT = "/sap/bc/adt"


@pytest.fixture
def sap(monkeypatch):
    """Fake SAP: URI -> source (404 if absent) or HTTP error code."""
    def install(sources):
        calls = []

        def req(method, uri):
            calls.append((method, uri))
            src = sources.get(uri, 404)
            if isinstance(src, int):
                return R(ok=False, status_code=src, text="boom")
            return R(ok=True, status_code=200, text=src)
        monkeypatch.setattr(s, "_req", req)
        return calls
    return install


def test_writes():
    for code in ["DELETE FROM mara.", "INSERT INTO mara VALUES ls.", "UPDATE mara SET x = 1."]:
        assert s.check_clean_core(code)["overall_level"] == "D"
    assert s.check_clean_core("INSERT ls INTO TABLE lt_x.")["findings"] == []


def test_check_http_error(monkeypatch):
    monkeypatch.setattr(s, "_req", lambda *a, **k: R(ok=False, status_code=500, text="x"))
    assert "NOT executed" in s.validate_code("ztest", "REPORT ztest.")


def test_message_attribute():
    assert s._messages('<a><checkMessage type="E" shortText="boom"/></a>') == [("E", "boom")]


@pytest.mark.parametrize("args, path", [
    (["ZTEST"], "programs/programs/ztest"),
    (["ZTEST", "PROG/I"], "programs/includes/ztest"),
    (["ZCDS", "CDS"], "ddic/ddl/sources/zcds"),
    (["ZCDS", "ddls"], "ddic/ddl/sources/zcds"),
    (["ZCDS", "DDLS/DF"], "ddic/ddl/sources/zcds"),
    (["ZIF_X", "INTF"], "oo/interfaces/zif_x"),
    (["/DMO/I_Flight", "CDS"], "ddic/ddl/sources/%2Fdmo%2Fi_flight"),
])
def test_read_source_types(sap, args, path):
    uri = f"{ADT}/{path}/source/main"
    calls = sap({uri: "source"})
    assert s.read_source(*args) == "source"
    assert calls == [("GET", uri)]


def test_read_source_class_with_local_includes(sap):
    base = f"{ADT}/oo/classes/zcl_x"
    sap({f"{base}/source/main": "CLASS zcl_x.", f"{base}/includes/definitions": " \n",
         f"{base}/includes/implementations": "CLASS lcl_y."})  # macros: 404
    assert s.read_source("ZCL_X", "CLAS") == \
        "CLASS zcl_x.\n\n* ----- implementations -----\nCLASS lcl_y."


def test_read_source_errors(sap):
    base = f"{ADT}/oo/classes/zcl_x"
    sap({f"{base}/source/main": "CLASS zcl_x.", f"{base}/includes/macros": 500})
    assert s.read_source("ZCL_X", "CLAS") == "Error 500: boom"  # não devolve classe incompleta
    assert s.read_source("ZCL_NOPE", "CLAS") == "Error 404: boom"


def test_read_source_invalid_type(sap):
    calls = sap({})
    with pytest.raises(ValueError, match="Unsupported object type 'TABL'"):
        s.read_source("MARA", "TABL")
    assert calls == []


def _node(kind, name, description=""):
    def tag(key, value):
        return f"<{key}>{value}</{key}>" if value else f"<{key}/>"
    return ("<SEU_ADT_REPOSITORY_OBJ_NODE>" + tag("OBJECT_TYPE", kind) + tag("OBJECT_NAME", name)
            + "<TECH_NAME>X</TECH_NAME>" + tag("DESCRIPTION", description)
            + "</SEU_ADT_REPOSITORY_OBJ_NODE>")


@pytest.fixture
def package_xml(monkeypatch):
    """Package tree with a category node, empty descriptions, a subpackage and an SAP error."""
    xml = ('<?xml version="1.0" encoding="utf-8"?><asx:abap xmlns:asx="http://www.sap.com/abapxml"><DATA>'
           + _node("DEVC/OC", "") + _node("BDEF/BDO", "ZC_ANIMAL")
           + _node("CLAS/OC", "ZBP_I_ANIMAL", "Implementação &amp; teste")
           + _node("DEVC/K", "ZSUB", "Subpacote") + _node("", "Erro ao carregar: ZX")
           + _node("TABL/DT", "ZTANIMAL") + "</DATA></asx:abap>")
    response = R(ok=True, status_code=200, text=xml, content=xml.encode(), raise_for_status=lambda: None)
    for module in (s, c):
        monkeypatch.setattr(module, "_req", lambda *a, **k: response)


def test_list_package_objects_empty_description(package_xml):
    assert s.list_package_objects("ZRAP") == [
        {"type": "BDEF/BDO", "name": "ZC_ANIMAL", "description": ""},
        {"type": "CLAS/OC", "name": "ZBP_I_ANIMAL", "description": "Implementação & teste"},
        {"error": "Erro ao carregar: ZX"},
        {"type": "TABL/DT", "name": "ZTANIMAL", "description": ""},
    ]


def test_scan_nodes_empty_description(package_xml):
    assert c._nodes("DEVC/K", "ZRAP") == [
        ("BDEF/BDO", "ZC_ANIMAL"), ("CLAS/OC", "ZBP_I_ANIMAL"), ("DEVC/K", "ZSUB"),
        ("", "Erro ao carregar: ZX"), ("TABL/DT", "ZTANIMAL"),
    ]


def test_unknown_package(monkeypatch):
    response = R(ok=True, status_code=200, text="", content=b"", raise_for_status=lambda: None)
    for module in (s, c):
        monkeypatch.setattr(module, "_req", lambda *a, **k: response)
    assert s.list_package_objects("ZNOPE") == []
    assert c.scan_package("ZNOPE").startswith(c.TEXTS["en"]["none"])
