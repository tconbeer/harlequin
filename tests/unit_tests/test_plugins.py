from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Callable
from unittest.mock import MagicMock

import pytest

from harlequin.core_options import DEFAULT_KEYMAP_NAMES
from harlequin.exception import HarlequinConfigError
from harlequin.keymap import HarlequinKeyMap
from harlequin.plugins import (
    adapter_names,
    load_adapter,
    load_adapter_plugins,
    load_keymap_plugins,
)


def _adapter_packages(code: str) -> str:
    """A snippet that runs `code`, then reports the adapters it imported."""
    return (
        f"{code}\n"
        "import sys\n"
        "print(','.join(sorted({m.split('.')[0] for m in list(sys.modules)"
        " if m.startswith('harlequin_')})))\n"
    )


def test_adapter_names_agree_with_the_loaded_adapters() -> None:
    """The cheap listing and the expensive one must name the same adapters.

    A subset, not equality: an installed adapter that won't import is named here
    and dropped by `load_adapter_plugins()`.
    """
    names = adapter_names()
    assert set(load_adapter_plugins().keys()) <= set(names)
    assert "duckdb" in names
    assert "sqlite" in names
    assert names == sorted(names)


def test_adapter_names_imports_no_adapter(
    run_python: Callable[[str], subprocess.CompletedProcess[str]],
) -> None:
    """Naming the installed adapters must not import any of them."""
    proc = run_python(
        _adapter_packages(
            "from harlequin.plugins import adapter_names\n"
            "assert 'duckdb' in adapter_names()"
        )
    )
    assert proc.stdout.strip() == ""


def test_load_adapter_loads_exactly_one_adapter(
    run_python: Callable[[str], subprocess.CompletedProcess[str]],
) -> None:
    assert load_adapter("duckdb") is load_adapter_plugins()["duckdb"]
    proc = run_python(
        _adapter_packages(
            "from harlequin.plugins import load_adapter\nload_adapter('duckdb')"
        )
    )
    assert proc.stdout.strip() == "harlequin_duckdb"


def test_load_adapter_raises_for_an_unknown_name() -> None:
    with pytest.raises(HarlequinConfigError) as exc_info:
        load_adapter("not-an-adapter")
    # names the adapter that was asked for, and the ones that could have been
    assert "not-an-adapter" in str(exc_info.value)
    assert "duckdb" in str(exc_info.value)


def test_load_adapter_raises_when_the_adapter_will_not_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A named adapter that won't import is fatal, unlike one found by scanning."""
    ep = MagicMock()
    ep.name = "broken"
    ep.load.side_effect = ImportError("no module named nope", name="nope")
    monkeypatch.setattr("harlequin.plugins.entry_points", lambda group: [ep])
    with pytest.raises(HarlequinConfigError) as exc_info:
        load_adapter("broken")
    assert "broken" in str(exc_info.value)
    assert "no module named nope" in str(exc_info.value)


def test_load_keymap_plugins() -> None:
    built_in_keymaps = load_keymap_plugins(user_defined_keymaps=[])
    assert len(built_in_keymaps) == 1
    assert DEFAULT_KEYMAP_NAMES[0] in built_in_keymaps
    assert isinstance(built_in_keymaps[DEFAULT_KEYMAP_NAMES[0]], HarlequinKeyMap)
    assert built_in_keymaps[DEFAULT_KEYMAP_NAMES[0]].bindings


def test_do_not_load_keymaps_that_duplicate_plugin_names() -> None:
    my_map = HarlequinKeyMap(name=DEFAULT_KEYMAP_NAMES[0], bindings=[])
    with pytest.raises(HarlequinConfigError) as exc_info:
        _ = load_keymap_plugins(user_defined_keymaps=[my_map])
    assert "vscode" in str(exc_info)


def test_plugin_load_failure_goes_to_stderr(
    run_python: Callable[[str], subprocess.CompletedProcess[str]],
) -> None:
    """A plug-in that won't import must not contaminate piped output."""
    proc = run_python(
        "from unittest.mock import MagicMock, patch\n"
        "ep = MagicMock()\n"
        "ep.name = 'broken'\n"
        "ep.load.side_effect = ImportError('no module named nope', name='nope')\n"
        "with patch('harlequin.plugins.entry_points', return_value=[ep]):\n"
        "    from harlequin.plugins import load_adapter_plugins\n"
        "    load_adapter_plugins()\n"
    )
    assert proc.stdout == ""
    assert "could not load the installed plug-in" in proc.stderr


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("boom while importing plugin"),
        OSError("cannot open shared object file"),
        ValueError("invalid value at module scope"),
        ImportError("import failed without a module name"),
    ],
)
def test_load_adapter_wraps_load_exceptions_as_config_errors(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """Any load exception from a named adapter raises HarlequinConfigError."""
    ep = MagicMock()
    ep.name = "broken"
    ep.load.side_effect = error
    monkeypatch.setattr("harlequin.plugins.entry_points", lambda group: [ep])
    with pytest.raises(HarlequinConfigError) as exc_info:
        load_adapter("broken")
    assert "broken" in exc_info.value.msg
    assert str(error) in exc_info.value.msg
    assert exc_info.value.__cause__ is error


def test_load_adapter_does_not_swallow_keyboard_interrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl-C while loading a plug-in is not an adapter import failure."""
    ep = MagicMock()
    ep.name = "broken"
    ep.load.side_effect = KeyboardInterrupt()
    monkeypatch.setattr("harlequin.plugins.entry_points", lambda group: [ep])
    with pytest.raises(KeyboardInterrupt):
        load_adapter("broken")


@pytest.mark.parametrize(
    "error",
    [
        ImportError("No module named 'missing_dep_xyz'", name="missing_dep_xyz"),
        ImportError("import failed without a module name"),
    ],
)
def test_plugin_scan_warning_names_the_plugin_not_the_import_error_name(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: ImportError,
) -> None:
    """The warning names the broken plug-in, not its missing dependency."""
    broken_ep = MagicMock()
    broken_ep.name = "broken"
    broken_ep.load.side_effect = error
    healthy_ep = MagicMock()
    healthy_ep.name = "healthy"
    healthy_ep.load.return_value = MagicMock()
    monkeypatch.setattr(
        "harlequin.plugins.entry_points", lambda group: [broken_ep, healthy_ep]
    )
    loaded = load_adapter_plugins()
    assert list(loaded) == ["healthy"]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "plug-in named broken" in captured.err
    assert "named None" not in captured.err
    assert "plug-in named missing_dep_xyz" not in captured.err
    assert str(error) in captured.err


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("boom while importing plugin"),
        OSError("cannot open shared object file"),
        ValueError("invalid value at module scope"),
    ],
)
def test_plugin_scan_warns_and_continues_on_non_import_exceptions(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    """A plug-in raising any exception warns and leaves other plug-ins loaded."""
    broken_ep = MagicMock()
    broken_ep.name = "broken"
    broken_ep.load.side_effect = error
    healthy_ep = MagicMock()
    healthy_ep.name = "healthy"
    healthy_ep.load.return_value = MagicMock()
    monkeypatch.setattr(
        "harlequin.plugins.entry_points", lambda group: [broken_ep, healthy_ep]
    )
    loaded = load_adapter_plugins()
    assert list(loaded) == ["healthy"]
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "plug-in named broken" in captured.err
    assert str(error) in captured.err


def _broken_plugin_env(tmp_path: Path, module_code: str) -> dict[str, str]:
    """An installed distribution whose `brokendemo` entry point raises on import."""
    plugin_root = tmp_path / "plugin_site"
    dist_info = plugin_root / "harlequin_broken_demo-0.1.dist-info"
    dist_info.mkdir(parents=True)
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: harlequin-broken-demo\nVersion: 0.1\n",
        encoding="utf-8",
    )
    (dist_info / "entry_points.txt").write_text(
        "[harlequin.adapter]\nbrokendemo = broken_demo_plugin\n", encoding="utf-8"
    )
    (plugin_root / "broken_demo_plugin.py").write_text(module_code, encoding="utf-8")
    pythonpath = os.pathsep.join(
        part for part in (str(plugin_root), os.environ.get("PYTHONPATH", "")) if part
    )
    return {"PYTHONPATH": pythonpath}


@pytest.mark.parametrize("mode", [["--spec"], ["--info"]])
def test_hsql_diagnostics_modes_survive_an_adapter_that_raises_on_import(
    tmp_path: Path,
    hsql_subprocess: Callable[..., subprocess.CompletedProcess[bytes]],
    mode: list[str],
) -> None:
    """`--spec` and `--info` still report other adapters when one raises."""
    env = _broken_plugin_env(
        tmp_path, "raise RuntimeError('boom while importing brokendemo')\n"
    )
    proc = hsql_subprocess(mode, env=env, timeout=60)
    stderr = proc.stderr.decode("utf-8")
    assert proc.returncode == 0, stderr
    assert "hit a bug in itself" not in stderr
    document: dict[str, Any] = json.loads(proc.stdout.decode("utf-8"))
    facts = document["adapters"]["brokendemo"]
    assert "brokendemo" in (facts["error"] or "")
    if mode == ["--spec"]:
        assert facts["options"] is None
        assert document["adapters"]["duckdb"]["options"]
    else:
        assert facts["capabilities"] == "unknown"
        assert isinstance(document["adapters"]["duckdb"]["capabilities"], dict)


def test_hsql_reports_an_adapter_that_raises_on_import_as_a_usage_error(
    tmp_path: Path,
    hsql_subprocess: Callable[..., subprocess.CompletedProcess[bytes]],
) -> None:
    """A broken adapter exits with USAGE (2), not internal-crash (70)."""
    env = _broken_plugin_env(
        tmp_path, "raise RuntimeError('boom while importing brokendemo')\n"
    )
    proc = hsql_subprocess(["-a", "brokendemo", "-c", "select 1"], env=env, timeout=60)
    stderr = proc.stderr.decode("utf-8")
    assert proc.returncode == 2, stderr
    assert "brokendemo" in stderr
    assert "boom while importing brokendemo" in stderr
    assert "hit a bug in itself" not in stderr
