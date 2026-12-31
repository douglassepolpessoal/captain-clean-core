from types import SimpleNamespace as R
import pytest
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
