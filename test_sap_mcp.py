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


def writes(source):
    return [f["line"] for f in s.check_clean_core(source)["findings"]
            if (f["level"], f["issue"]) == ("D", "Direct write on standard table")]


@pytest.mark.parametrize("source", [
    # EML do RAP
    "MODIFY ENTITIES OF /dmo/i_travel_m IN LOCAL MODE\n ENTITY travel\n UPDATE FIELDS ( status )\n WITH lt.",
    "MODIFY ENTITIES OF i_x\n ENTITY travel\n UPDATE FROM travel\n ENTITY booking\n DELETE FROM keys.",
    "MODIFY ENTITY i_x UPDATE SET FIELDS WITH lt.",
    "DATA t TYPE TABLE FOR UPDATE /dmo/i_travel_m.",
    # comentários e strings
    "* UPDATE mara SET x = 1.",
    "  \" UPDATE mara SET x = 1.",
    "IF <b> IS NOT ASSIGNED.\" Special case: record already in temporary update buffer",
    "x = 1. \" don't UPDATE mara SET x = 1.",
    "lv = 'a. UPDATE mara SET x = 1.'.",
    "lv = `a. DELETE FROM mara.`.",
    "lv = |a. INSERT INTO mara VALUES x.|.",
    # constantes, enums, componentes e métodos
    "IF mode = /dmo/cl_flight_legacy=>change_mode-update AND x = abap_true.",
    "TYPES: BEGIN OF ENUM e STRUCTURE s,\n update VALUE 'U',\n delete VALUE 'D',\n END OF ENUM e STRUCTURE s.",
    "update = abap_true.",
    "update( ). lo->delete( ).",
    "CALL FUNCTION 'Z_X' IN UPDATE TASK.",
    # tabelas internas
    "INSERT ls INTO TABLE items.",
    "INSERT LINES OF a FROM 1 TO 2 INTO TABLE b.",
    "INSERT VALUE #( a = 1 ) INTO TABLE items.",
    "MODIFY TABLE items FROM ls.",
    "MODIFY lt_x FROM ls.",
    "MODIFY items FROM ls INDEX 1.",
    "MODIFY items FROM ls TRANSPORTING a WHERE b = 1.",
    "DATA items TYPE TABLE OF mara.\nMODIFY items FROM ls.",
    "SELECT * FROM ztab INTO TABLE @DATA(items).\nDELETE items FROM 3.",
    "DELETE items FROM 1 TO 3.",
    "DELETE items WHERE a = 1.",
    "DELETE TABLE items FROM ls.",
    "DELETE ADJACENT DUPLICATES FROM items.",
    "MODIFY me->items FROM ls. MODIFY <items> FROM ls.",
    # outros comandos e tabelas próprias
    "MODIFY SCREEN FROM ls. DELETE FROM MEMORY ID 'X'. DELETE FROM DATABASE indx(xx) ID 'X'.",
    "INSERT REPORT prog FROM lt.",
    "UPDATE ztab SET x = 1. INSERT ytab FROM ls. DELETE FROM ztab. MODIFY ztab FROM TABLE @lt.",
])
def test_not_direct_write(source):
    assert writes(source) == []


@pytest.mark.parametrize("table", ["mara", "/dmo/travel"])
@pytest.mark.parametrize("source", [
    "INSERT INTO {} VALUES ls.",
    "INSERT {} FROM ls.",
    "INSERT {} FROM TABLE @lt ACCEPTING DUPLICATE KEYS.",
    "UPDATE {} SET x = 1 WHERE y = 2.",
    "UPDATE {} FROM TABLE @lt.",
    "UPDATE {} CLIENT SPECIFIED SET x = 1.",
    "UPDATE {}.",
    "MODIFY {} FROM ls.",
    "MODIFY {} FROM TABLE @lt.",
    "MODIFY {} FROM @( VALUE #( a = 1 ) ).",
    "DELETE FROM {}.",
    "DELETE FROM {} WHERE x = 1.",
    "DELETE {} FROM ls.",
    "DELETE {} FROM TABLE @lt.",
    "IF a = 1. UPDATE {} SET x = 'a.b'. ENDIF.",
])
def test_direct_write(source, table):
    assert writes(source.format(table)) == [1]


def test_direct_write_lines():
    assert writes("* x\nUPDATE\n  mara\n  SET a = 1.\n\nDELETE FROM mara.") == [3, 6]
    assert writes("DELETE FROM: mara,\n  ztab,\n  /dmo/travel.") == [1, 3]
    assert writes("INSERT:\n  mara FROM ls,\n  marc FROM ls.") == [2, 3]
    assert writes("\nUPDATE mara SET: a = 1,\n  b = 2.") == [2]
    assert writes("x = a\n  * b.\nUPDATE mara SET a = 1.") == [3]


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
