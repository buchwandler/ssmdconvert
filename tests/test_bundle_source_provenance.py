from __future__ import annotations

from pathlib import Path

from epub_support import make_epub

import ssmdconvert


def test_inspect_bundle_source_provenance_matches_and_detects_changed_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "story.md"
    source.write_text("# Story\n\nOriginal text.\n", encoding="utf-8")
    bundle = tmp_path / "story.ssmd-bundle"
    ssmdconvert.convert_bundle(source, output=bundle)

    matching = ssmdconvert.inspect_bundle_source_provenance(source, bundle)
    assert matching.state == "match"
    assert matching.matches is True
    assert matching.source_sha256_matches is True
    assert matching.replacement_safe is True

    source.write_text("# Story\n\nChanged text.\n", encoding="utf-8")
    stale = ssmdconvert.inspect_bundle_source_provenance(source, bundle)
    assert stale.state == "stale"
    assert stale.matches is False
    assert stale.source_sha256_matches is False
    assert stale.replacement_safe is True


def test_source_provenance_does_not_certify_replacement_of_edited_bundle(
    tmp_path: Path,
) -> None:
    source = tmp_path / "story.md"
    source.write_text("# Story\n\nOriginal text.\n", encoding="utf-8")
    bundle = tmp_path / "story.ssmd-bundle"
    ssmdconvert.convert_bundle(source, output=bundle)

    workspace = ssmdconvert.load_bundle_workspace(bundle)
    document_path = bundle / workspace.value.status.path
    document_path.write_text('---\nssmd_version: "0.9"\n---\n\nEdited.\n', encoding="utf-8")

    inspection = ssmdconvert.inspect_bundle_source_provenance(source, bundle)
    assert inspection.state == "stale"
    assert inspection.replacement_safe is False
    assert inspection.replacement_safe is False
    assert "user-edited" in (inspection.reason or "")


def test_source_provenance_compares_same_path_speech_profile_edits(
    tmp_path: Path,
) -> None:
    source = tmp_path / "speech.epub"

    make_epub(source, chapter_one_suffix=" The ID was checked.")
    profile_path = tmp_path / "speech.toml"
    profile_path.write_text(
        'schema = "ssmdconvert-speech-profile"\nversion = 1\nderive_possessives = true\n\n'
        '[replacements]\n"ID" = "eye dee"\n',
        encoding="utf-8",
    )
    bundle = tmp_path / "speech.ssmd-bundle"
    first_profile = ssmdconvert.load_speech_profile(profile_path)
    options = ssmdconvert.BookConversionOptions(chapters="1")
    ssmdconvert.convert_bundle(source, output=bundle, chapters="1", speech_profile=first_profile)

    matching = ssmdconvert.inspect_bundle_source_provenance(
        source,
        bundle,
        expected_conversion_options=options,
        expected_speech_profile=first_profile,
    )
    assert matching.state == "match"
    assert matching.conversion_identity_state == "match"
    assert matching.expected_conversion_identity == matching.bundle_conversion_identity

    profile_path.write_text(
        'schema = "ssmdconvert-speech-profile"\nversion = 1\nderive_possessives = true\n\n'
        '[replacements]\n"ID" = "I D"\n',
        encoding="utf-8",
    )
    changed_profile = ssmdconvert.load_speech_profile(profile_path)
    stale = ssmdconvert.inspect_bundle_source_provenance(
        source,
        bundle,
        expected_conversion_options=options,
        expected_speech_profile=changed_profile,
    )
    assert stale.state == "stale"
    assert stale.source_name_matches is True
    assert stale.source_sha256_matches is True
    assert stale.conversion_identity_state == "stale"
    assert stale.replacement_safe is True


def test_source_provenance_compares_effective_overrides_and_stable_settings(
    tmp_path: Path,
) -> None:
    source = tmp_path / "speech.epub"

    make_epub(source, chapter_one_suffix=" The ID was checked.")
    bundle = tmp_path / "speech.ssmd-bundle"
    base_profile = ssmdconvert.empty_speech_profile()
    ssmdconvert.convert_bundle(source, output=bundle, chapters="1", speech_profile=base_profile)
    overrides = {"ID": "I D", "NASA": "N A S A"}
    ssmdconvert.convert_bundle(
        source,
        output=bundle,
        chapters="1",
        pronunciations=overrides,
        force=True,
    )
    options = ssmdconvert.BookConversionOptions(
        chapters="1",
        speech=ssmdconvert.SpeechOptions(pronunciations=overrides),
    )

    matching = ssmdconvert.inspect_bundle_source_provenance(
        source, bundle, expected_conversion_options=options
    )
    reordered = ssmdconvert.inspect_bundle_source_provenance(
        source,
        bundle,
        expected_conversion_options=ssmdconvert.BookConversionOptions(
            chapters="1",
            speech=ssmdconvert.SpeechOptions(pronunciations={"NASA": "N A S A", "ID": "I D"}),
        ),
    )
    assert matching.state == "match"
    assert matching.expected_conversion_identity == reordered.expected_conversion_identity
    assert matching.expected_conversion_identity == matching.bundle_conversion_identity

    changed = ssmdconvert.inspect_bundle_source_provenance(
        source,
        bundle,
        expected_conversion_options=ssmdconvert.BookConversionOptions(
            chapters="1",
            speech=ssmdconvert.SpeechOptions(pronunciations={"ID": "eye dee"}),
        ),
    )
    assert changed.state == "stale"
    assert changed.conversion_identity_state == "stale"
    assert changed.replacement_safe is True

    changed_policy = ssmdconvert.inspect_bundle_source_provenance(
        source,
        bundle,
        expected_conversion_options=ssmdconvert.BookConversionOptions(
            chapters="1",
            speech=ssmdconvert.SpeechOptions(spacy="lg", pronunciations=overrides),
        ),
    )
    assert changed_policy.state == "stale"
    assert changed_policy.conversion_identity_state == "stale"


def test_source_provenance_does_not_certify_legacy_identity_or_edited_content(
    tmp_path: Path,
) -> None:
    import json

    source = tmp_path / "speech.epub"

    make_epub(source, chapter_one_suffix=" The ID was checked.")
    bundle = tmp_path / "speech.ssmd-bundle"
    options = ssmdconvert.BookConversionOptions(chapters="1")
    ssmdconvert.convert_bundle(source, output=bundle, chapters="1", speech_semantics="preserve")

    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.pop("conversion_identity", None)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    legacy = ssmdconvert.inspect_bundle_source_provenance(
        source, bundle, expected_conversion_options=options
    )
    assert legacy.state == "stale"
    assert legacy.conversion_identity_state == "unknown"
    assert legacy.replacement_safe is True

    workspace = ssmdconvert.load_bundle_workspace(bundle)
    chapter_path = bundle / workspace.value.chapters[0].path
    chapter_path.write_text('---\nssmd_version: "0.9"\n---\n\nEdited.\n', encoding="utf-8")
    edited = ssmdconvert.inspect_bundle_source_provenance(
        source, bundle, expected_conversion_options=options
    )
    assert edited.state == "stale"
    assert edited.replacement_safe is False
    refreshed = ssmdconvert.refresh_bundle_workspace(bundle)
    assert refreshed.value.dirty is False
    refreshed_edit = ssmdconvert.inspect_bundle_source_provenance(
        source, bundle, expected_conversion_options=options
    )
    assert refreshed_edit.state == "stale"
    assert refreshed_edit.replacement_safe is False


def test_document_conversion_identity_is_persisted_and_pack_preserved(tmp_path: Path) -> None:
    import json
    import zipfile

    source = tmp_path / "story.md"
    source.write_text("# Story\n\nThe ID is valid.\n", encoding="utf-8")
    bundle = tmp_path / "story.ssmd-bundle"
    pronunciations = {"ID": "I D"}
    ssmdconvert.convert_bundle(
        source,
        output=bundle,
        language="en-US",
        pronunciations=pronunciations,
    )
    options = ssmdconvert.DocumentConversionOptions(language="en-US")
    matching = ssmdconvert.inspect_bundle_source_provenance(
        source,
        bundle,
        expected_conversion_options=options,
        expected_pronunciations=pronunciations,
    )
    assert matching.state == "match"
    assert matching.conversion_identity_state == "match"

    packed = ssmdconvert.pack_bundle(bundle)
    with zipfile.ZipFile(packed) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["conversion_identity"] == matching.bundle_conversion_identity
    assert len(manifest["conversion_content_fingerprint"]) == 64

    changed = ssmdconvert.inspect_bundle_source_provenance(
        source,
        bundle,
        expected_conversion_options=ssmdconvert.DocumentConversionOptions(language="en-GB"),
        expected_pronunciations=pronunciations,
    )
    assert changed.state == "stale"
    assert changed.conversion_identity_state == "stale"
