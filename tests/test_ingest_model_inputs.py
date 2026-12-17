"""Inputs from outside the repo that two ingest tests read: each comes from an environment variable.

The page checker (MERIDIAN_PAGE_CHECKER) and the pilot source (MERIDIAN_PILOT_SOURCE) live on the
machine that has them, never in the repo. With the variable unset, or naming no file, the test that
needs the input skips with a line saying which variable to set; it never falls back to a path.
"""

import pytest
import test_ingest_copy_rule as copy_rule_tests
import test_ingest_extract_model as model_tests


@pytest.mark.parametrize("value", [None, "", "C:/nowhere/check_pages.py"])
def test_the_page_checker_skips_unless_its_variable_names_a_file(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("MERIDIAN_PAGE_CHECKER", raising=False)
    else:
        monkeypatch.setenv("MERIDIAN_PAGE_CHECKER", value)
    with pytest.raises(pytest.skip.Exception, match="MERIDIAN_PAGE_CHECKER"):
        copy_rule_tests._checker()


def test_the_page_checker_is_read_from_the_variable(monkeypatch, tmp_path):
    f = tmp_path / "check_pages.py"
    f.write_text("MARK = 'from the variable'\n", encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_PAGE_CHECKER", str(f))
    assert copy_rule_tests._checker().MARK == "from the variable"


@pytest.mark.parametrize("value", [None, "", "C:/nowhere/source.md"])
def test_the_pilot_vault_skips_unless_its_variable_names_a_file(monkeypatch, tmp_path, value):
    if value is None:
        monkeypatch.delenv("MERIDIAN_PILOT_SOURCE", raising=False)
    else:
        monkeypatch.setenv("MERIDIAN_PILOT_SOURCE", value)
    with pytest.raises(pytest.skip.Exception, match="MERIDIAN_PILOT_SOURCE"):
        model_tests.make_pilot_vault(tmp_path)
    assert not (tmp_path / "vault").exists()
