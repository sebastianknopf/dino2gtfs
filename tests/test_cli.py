import os
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from dino2gtfs.cli import main
from dino2gtfs.domain.errors import InputError
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult
from dino2gtfs.profiles.dino212_default.profile import Dino212Profile

def test_inspection_continues_after_inspector_error():
    class FailingInspector:
        def inspect(self, database, settings):
            raise InputError("broken first source")

    class SucceedingInspector:
        def inspect(self, database, settings):
            return InspectionResult(warnings=(), errors=())

    profile = Dino212Profile()
    profile.inspectors = (FailingInspector, SucceedingInspector)
    from dino2gtfs.infrastructure.sqlite import temporary_database
    with temporary_database() as database:
        result = profile.inspect(database, {})

    assert [finding.message for finding in result.errors] == ["broken first source"]

def test_profiles(capsys):
    assert main(["profiles"]) == 0
    assert "dino212_default" in capsys.readouterr().out

def test_inspect_imports_and_runs_profile_inspector(tmp_path, monkeypatch):
    source = tmp_path / "in.zip"
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID;NAME\n1;Test\n")

    rows = []
    inspector = Mock()
    def inspect(database, settings):
        rows.extend(database.execute("SELECT ID, NAME FROM dino_stop").fetchall())
        return InspectionResult(warnings=(), errors=())
    inspector.inspect.side_effect = inspect
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=inspector.convert,
                                                     inspect=inspector.inspect))

    assert main(["inspect", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source)]) == 0
    inspector.inspect.assert_called_once()
    _, settings = inspector.inspect.call_args.args
    assert rows == [("1", "Test")]
    assert settings == {"input": {"encoding": "utf-8"}}

def test_inspect_returns_error_for_findings_and_persists_database(tmp_path, monkeypatch):
    source = tmp_path / "in.zip"
    config = tmp_path / "config.yaml"
    database_path = tmp_path / "inspect.db3"
    config.write_text("input:\n  encoding: utf-8\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID;NAME\n1;Test\n")

    finding = InspectionFinding("ERROR", "StopTransformer", "stop.din row 1: invalid value")
    inspector = Mock()
    inspector.inspect.return_value = InspectionResult(warnings=(), errors=(finding,))
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=Mock(), inspect=inspector.inspect))

    assert main(["inspect", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source), "--database", str(database_path)]) == 1
    with closing(sqlite3.connect(database_path)) as database:
        assert database.execute("SELECT ID, NAME FROM dino_stop").fetchall() == [("1", "Test")]

@pytest.mark.parametrize(("level", "warning_visible"), [("warning", True), ("error", False)])
def test_inspect_level_filters_only_findings(tmp_path, monkeypatch, level, warning_visible):
    source = tmp_path / "in.zip"
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID;NAME\n1;Test\n")

    warning = InspectionFinding("WARNING", "StopTransformer", "stop.din row 1: missing optional value")
    inspector = Mock()
    inspector.inspect.return_value = InspectionResult(warnings=(warning,), errors=())
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=Mock(), inspect=inspector.inspect))
    warning_log = Mock()
    monkeypatch.setattr("dino2gtfs.cli.LOGGER.warning", warning_log)
    monkeypatch.setattr("dino2gtfs.cli.LOGGER.error", Mock())

    assert main(["inspect", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source), "--level", level]) == 0
    assert warning_log.called is warning_visible

@pytest.mark.parametrize(("level", "expected"), [
    ("warning", ["warning: w1", "error: e1", "warning: w2", "error: e2"]),
    ("error", ["error: e1", "error: e2"]),
])
def test_inspect_level_keeps_the_order_of_checks(tmp_path, monkeypatch, level, expected):
    source = tmp_path / "in.zip"
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID;NAME\n1;Test\n")

    findings = (
        InspectionFinding("WARNING", "A", "w1"), InspectionFinding("ERROR", "A", "e1"),
        InspectionFinding("WARNING", "B", "w2"), InspectionFinding("ERROR", "B", "e2"),
    )
    result = InspectionResult(warnings=(findings[0], findings[2]), errors=(findings[1], findings[3]),
                              findings=findings)
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=Mock(), inspect=lambda *_: result))
    output = []
    monkeypatch.setattr("dino2gtfs.cli.LOGGER.warning", lambda message: output.append(f"warning: {message}"))
    monkeypatch.setattr("dino2gtfs.cli.LOGGER.error", lambda message: output.append(f"error: {message}"))

    assert main(["inspect", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source), "--level", level]) == 1
    assert output == expected

def test_convert_imports_before_calling_profile(tmp_path, monkeypatch):
    source = tmp_path / "in.zip"
    destination = tmp_path / "out.zip"
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID;NAME\n1;Test\n")

    rows = []
    converter = Mock()
    def convert(db, destination, settings):
        rows.extend(db.execute("SELECT ID, NAME FROM dino_stop").fetchall())
        db.execute("INSERT INTO gtfs_agency (agency_name, agency_url, agency_timezone) VALUES ('Test', 'https://example.com', 'UTC')")
    converter.convert.side_effect = convert
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=converter.convert, inspect=Mock()))
    assert main(["convert", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    assert rows == [("1", "Test")]
    assert converter.convert.call_count == 1
    _, actual_destination, settings = converter.convert.call_args.args
    assert actual_destination == destination
    assert settings == {"input": {"encoding": "utf-8"}}
    with ZipFile(destination) as archive:
        assert "Test,https://example.com,UTC" in archive.read("agency.txt").decode("utf-8")

def test_convert_does_not_run_converter_on_import_failure(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    converter = Mock()
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=converter.convert, inspect=Mock()))
    assert main(["convert", "--profile", "another_profile", "--config", str(config),
                 "--input", str(tmp_path / "missing.zip"), "--output", str(tmp_path / "out.zip")]) == 3
    converter.convert.assert_not_called()

def test_inspect_does_not_run_inspector_on_import_failure(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    inspector = Mock()
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=Mock(), inspect=inspector.inspect))
    assert main(["inspect", "--profile", "another_profile", "--config", str(config),
                 "--input", str(tmp_path / "missing.zip")]) == 3
    inspector.inspect.assert_not_called()


@pytest.mark.parametrize("fail", [False, True])
def test_persistent_database_replaces_existing_and_preserves_import(tmp_path, monkeypatch, fail):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = tmp_path / "config.yaml"
    database_path = tmp_path / "debug.db3"
    config.write_text("input:\n  encoding: utf-8\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID;NAME\n1;Test\n")
    with closing(sqlite3.connect(database_path)) as old_db:
        old_db.execute("CREATE TABLE old_data (value TEXT)")
        old_db.commit()

    def convert(db, destination, settings):
        db.execute("INSERT INTO gtfs_agency (agency_name, agency_url, agency_timezone) VALUES ('Test', 'https://example.com', 'UTC')")
        if fail:
            raise RuntimeError("conversion failed")

    converter = Mock()
    converter.convert.side_effect = convert
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=converter.convert, inspect=Mock()))
    result = main(["convert", "--profile", "another_profile", "--config", str(config),
                   "--input", str(source), "--output", str(destination), "--database", str(database_path)])
    assert result == (1 if fail else 0)
    with closing(sqlite3.connect(database_path)) as db:
        assert db.execute("SELECT ID, NAME FROM dino_stop").fetchall() == [("1", "Test")]
        assert db.execute("SELECT name FROM sqlite_master WHERE name = 'old_data'").fetchall() == []
        assert db.execute("SELECT agency_name FROM gtfs_agency").fetchall() == ([] if fail else [("Test",)])


@pytest.mark.parametrize("conflict", ["input", "output", "config", "hardlink"])
def test_database_path_cannot_replace_input_output_or_config(tmp_path, monkeypatch, conflict):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    source.write_bytes(b"input")
    destination.write_bytes(b"output")
    database_path = {"input": source, "output": destination, "config": config}.get(conflict, tmp_path / "hardlink.db3")
    if conflict == "hardlink":
        try:
            os.link(source, database_path)
        except OSError as exc:
            pytest.skip(f"Hard links unavailable: {exc}")

    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=Mock(), inspect=Mock()))
    assert main(["convert", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source), "--output", str(destination), "--database", str(database_path)]) == 2
    assert source.read_bytes() == b"input"
    assert destination.read_bytes() == b"output"
    assert config.read_text() == "input:\n  encoding: utf-8\n"


def test_database_replacement_refuses_sqlite_sidecars(tmp_path, monkeypatch):
    database_path = tmp_path / "debug.db3"
    database_path.write_bytes(b"existing")
    (tmp_path / "debug.db3-wal").write_bytes(b"sidecar")
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=Mock(), inspect=Mock()))
    assert main(["convert", "--profile", "another_profile", "--config", str(config),
                 "--input", str(tmp_path / "in.zip"), "--output", str(tmp_path / "out.zip"),
                 "--database", str(database_path)]) == 2
    assert database_path.read_bytes() == b"existing"


def test_output_cannot_replace_config(tmp_path, monkeypatch):
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\n")
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=Mock(), inspect=Mock()))
    assert main(["convert", "--profile", "another_profile", "--config", str(config),
                 "--input", str(tmp_path / "in.zip"), "--output", str(config)]) == 2
    assert config.read_text() == "input:\n  encoding: utf-8\n"


def test_cli_applies_notice_feature_flag(tmp_path, monkeypatch):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = tmp_path / "config.yaml"
    config.write_text("input:\n  encoding: utf-8\nfeatures:\n  notices: false\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID\n1\n")
    converter = Mock()
    converter.convert.side_effect = lambda db, destination, settings: db.execute(
        "INSERT INTO gtfs_notices VALUES ('n', 'Notice')"
    )
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=converter.convert, inspect=Mock()))
    assert main(["convert", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive:
        assert "notices.txt" not in archive.namelist()
        assert "stops.txt" in archive.namelist()


def test_export_failure_rolls_back_conversion_and_preserves_output(tmp_path, monkeypatch):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = tmp_path / "config.yaml"
    database_path = tmp_path / "debug.db3"
    destination.write_bytes(b"existing")
    config.write_text("input:\n  encoding: utf-8\n")
    with ZipFile(source, "w") as archive:
        archive.writestr("stop.din", "ID\n1\n")
    converter = Mock()
    converter.convert.side_effect = lambda db, destination, settings: db.execute(
        "INSERT INTO gtfs_stops (stop_id, stop_name) VALUES ('s', 'invalid\nname')"
    )
    monkeypatch.setattr("dino2gtfs.cli.get_profile",
                        lambda name: SimpleNamespace(name=name, convert=converter.convert, inspect=Mock()))
    assert main(["convert", "--profile", "another_profile", "--config", str(config),
                 "--input", str(source), "--output", str(destination), "--database", str(database_path)]) == 1
    assert destination.read_bytes() == b"existing"
    with closing(sqlite3.connect(database_path)) as db:
        assert db.execute("SELECT ID FROM dino_stop").fetchall() == [("1",)]
        assert db.execute("SELECT * FROM gtfs_stops").fetchall() == []
