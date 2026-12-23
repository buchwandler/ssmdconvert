from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from ssmdconvert.analysis.prepare import analyze_ssmd_source
from ssmdconvert.errors import MaterializationError
from ssmdconvert.speech.audit import audit_ssmd
from ssmdconvert.speech.mapping import map_analysis_changes
from ssmdconvert.speech.profile import effective_replacements, parse_speech_profile
from ssmdconvert.speech.reporting import build_speech_freeze_report
from ssmdconvert.speech.workflows import materialize_analysis, summarize_changes


def _document(body: str, *, language: str | None = "en-US") -> str:
    language_line = f"language: {language}\n" if language is not None else ""
    return f'---\nssmd_version: "0.9"\n{language_line}---\n{body}\n'


def test_speech_audit_uses_ttsready_changes_and_keeps_generic_ids(tmp_path: Path) -> None:
    path = tmp_path / "audit.ssmd"
    path.write_text(_document("Measure 5 kg."), encoding="utf-8")

    report = audit_ssmd(path)

    assert report.mapped_changes
    assert report.mapped_changes[0].change.id.startswith("chg:v1:")
    assert report.mapped_changes[0].change.source == "5 kg"
    assert report.mapped_changes[0].change.replacement == "five kilograms"
    assert report.mapped_changes[0].change.provenance["origin"] == "spokenform"


def test_shared_materialization_preserves_visible_text_and_is_idempotent(tmp_path: Path) -> None:
    source = _document("Dr. Smith has 5 kg.")
    path = tmp_path / "source.ssmd"
    output = tmp_path / "annotated.ssmd"
    path.write_text(source, encoding="utf-8")

    analysis = analyze_ssmd_source(path)
    first = materialize_analysis(analysis)
    output.write_text(first.section_ssmd[analysis.sections[0].id], encoding="utf-8")

    frozen_analysis = analyze_ssmd_source(output)
    second = materialize_analysis(frozen_analysis)

    assert output.read_text(encoding="utf-8") != source
    assert "{sub=" in output.read_text(encoding="utf-8")
    assert (
        first.section_ssmd[analysis.sections[0].id]
        == second.section_ssmd[frozen_analysis.sections[0].id]
    )
    assert analysis.structures[analysis.sections[0].id].clean_text == (
        frozen_analysis.structures[frozen_analysis.sections[0].id].clean_text
    )
    assert path.read_text(encoding="utf-8") == source


def test_id_override_materialization_preserves_exact_source_mapping(tmp_path: Path) -> None:
    source = _document("ID. ID's owner left. ID’s owner left. id remains.")
    path = tmp_path / "id-override.ssmd"
    path.write_text(source, encoding="utf-8")

    profile = parse_speech_profile(
        """schema = "ssmdconvert-speech-profile"
version = 1
[replacements]
"ID" = "eye dee"
"""
    )
    profile_replacements = effective_replacements(profile)
    analysis = analyze_ssmd_source(
        path,
        include_titles=False,
        pronunciations=profile_replacements,
    )
    mapped = map_analysis_changes(analysis)
    id_changes = [item for item in mapped if item.change.source in {"ID", "ID's", "ID’s"}]

    assert len(id_changes) == 3
    for item in id_changes:
        assert item.mapping_status == "exact"
        assert item.raw_source_start is not None
        assert item.raw_source_end is not None
        section = analysis.sections[0]
        assert section.ssmd[item.raw_source_start : item.raw_source_end] == item.change.source

    result = materialize_analysis(analysis)
    frozen = result.section_ssmd[analysis.sections[0].id]
    assert frozen.count('[ID]{sub="eye dee"}') == 1
    assert "[ID's]{sub=\"eye dee's\"} owner left." in frozen
    assert '[ID’s]{sub="eye dee’s"} owner left.' in frozen
    assert "id remains." in frozen
    assert path.read_text(encoding="utf-8") == source


def test_materialization_refuses_unresolved_language_without_writing(tmp_path: Path) -> None:
    path = tmp_path / "unresolved.ssmd"
    path.write_text(_document("Measure 5 kg.", language=None), encoding="utf-8")
    analysis = analyze_ssmd_source(path)

    assert any(issue.code == "analysis.language_unresolved" for issue in analysis.issues)
    with pytest.raises(MaterializationError, match="language is unresolved"):
        materialize_analysis(analysis)


def test_versioned_freeze_report_counts_complete_and_incomplete_outcomes(tmp_path: Path) -> None:
    path = tmp_path / "report.ssmd"
    path.write_text(_document("Measure 5 kg."), encoding="utf-8")
    analysis = analyze_ssmd_source(path)
    result = materialize_analysis(analysis)

    complete = build_speech_freeze_report(analysis, result.changes, result.summary)
    assert complete["format"] == "ssmdconvert-speech-freeze-report"
    assert complete["version"] == 1
    assert complete["status"] == "complete"
    assert complete["complete"] is True
    assert complete["summary"]["unresolved"] == 0
    assert complete["summary"]["changes_total"] == len(complete["changes"])
    assert complete["provenance"]["source_sha256"] == analysis.source.source_sha256
    assert complete["provenance"]["prepared_fingerprint"]
    assert complete["changes"][0]["final_disposition"] == "applied"
    json.dumps(complete)

    mapped = map_analysis_changes(analysis)
    injected_failure = (
        replace(mapped[0], materialization_status="unresolved", reason="injected failure"),
        *mapped[1:],
    )
    incomplete_summary = summarize_changes(injected_failure)
    incomplete = build_speech_freeze_report(analysis, injected_failure, incomplete_summary)
    assert incomplete["status"] == "incomplete"
    assert incomplete["complete"] is False
    assert incomplete["summary"]["unresolved"] == 1
    assert incomplete["changes"][0]["final_disposition"] == "unresolved"
    json.dumps(incomplete)
