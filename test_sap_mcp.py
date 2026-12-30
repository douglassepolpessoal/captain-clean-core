from types import SimpleNamespace as R
import sap_mcp as s


def test_writes():
    for code in ["DELETE FROM mara.", "INSERT INTO mara VALUES ls.", "UPDATE mara SET x = 1."]:
        assert s.check_clean_core(code)["overall_level"] == "D"
    assert s.check_clean_core("INSERT ls INTO TABLE lt_x.")["findings"] == []


def test_check_http_error(monkeypatch):
    monkeypatch.setattr(s, "_req", lambda *a, **k: R(ok=False, status_code=500, text="x"))
    assert "NOT executed" in s.validate_code("ztest", "REPORT ztest.")


def test_message_attribute():
    assert s._messages('<a><checkMessage type="E" shortText="boom"/></a>') == [("E", "boom")]
