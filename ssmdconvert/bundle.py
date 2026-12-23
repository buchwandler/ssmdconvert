"""Kind-neutral public API for canonical SSMD bundle workspaces."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from . import _book_bundle, _document_bundle
from .bundle_identity import (
    BundleKind,
    BundleStorage,
    default_bundle_archive_path,
    default_bundle_workspace_path,
    probe_bundle_kind,
    require_bundle_archive_path,
    require_bundle_workspace_path,
)
from .conversion_identity import (
    BUNDLE_CONVERSION_IDENTITY_SCHEMA,
    bundle_content_fingerprint,
    conversion_identity_fingerprint,
)
from .errors import BundleIdentityError
from .linguistics import SpacyPolicy
from .models import (
    Book,
    BookInspection,
    BookWorkspace,
    Document,
    DocumentWorkspace,
    SsmdDocument,
)
from .options import BookConversionOptions, DocumentConversionOptions
from .policy import SequenceFallbackMode
from .progress import ProgressCallback
from .results import BookConversionResult

if TYPE_CHECKING:
    from .speech.profile import SpeechReplacementProfile
else:
    SpeechReplacementProfile = Any

BundleValue = Book | SsmdDocument
BundleInspectionValue = BookInspection | Book | Document | SsmdDocument
BundleWorkspaceValue = BookWorkspace | DocumentWorkspace


@dataclass(frozen=True, slots=True)
class BundleInspection:
    kind: BundleKind
    value: BundleInspectionValue


@dataclass(frozen=True, slots=True)
class BundleSourceProvenanceInspection:
    """Read-only comparison of a source file with bundle provenance."""

    source: Path
    bundle: Path
    source_kind: BundleKind
    bundle_kind: BundleKind
    source_name: str
    bundle_source_name: str | None
    source_sha256: str
    bundle_source_sha256: str
    source_name_matches: bool
    source_sha256_matches: bool
    state: Literal["match", "stale"]
    replacement_safe: bool
    reason: str | None = None
    conversion_identity_state: Literal["match", "stale", "unknown"] | None = None
    expected_conversion_identity: str | None = None
    bundle_conversion_identity: str | None = None

    @property
    def matches(self) -> bool:
        return self.state == "match"


@dataclass(frozen=True, slots=True)
class BundleConversionResult:
    kind: BundleKind
    value: BookConversionResult | SsmdDocument
    output: Path | None = None


@dataclass(frozen=True, slots=True)
class LoadedBundle:
    kind: BundleKind
    value: BundleValue


@dataclass(frozen=True, slots=True)
class BundleWorkspace:
    kind: BundleKind
    value: BundleWorkspaceValue


def _require_storage_path(path: str | Path) -> Path:
    source = Path(path).expanduser()
    if source.name.endswith(".ssmd-bundle"):
        return require_bundle_workspace_path(source)
    if source.name.endswith(".ssmd-bundle.zip"):
        return require_bundle_archive_path(source)
    raise BundleIdentityError(
        f"{source}: expected an .ssmd-bundle workspace or .ssmd-bundle.zip archive"
    )


def inspect_bundle_source(source: str | Path) -> BundleInspection:
    """Inspect a supported source or canonical bundle and include its detected kind."""
    path = Path(source).expanduser()
    if path.name.endswith((".ssmd-bundle", ".ssmd-bundle.zip")):
        loaded = load_bundle(path)
        return BundleInspection(kind=loaded.kind, value=loaded.value)
    from .services.bundle_conversion import detect_source_kind

    kind = detect_source_kind(path)
    if kind == "book":
        from .books import inspect_book

        value: BundleInspectionValue = inspect_book(path)
    else:
        from .api import inspect_document

        value = inspect_document(path)
    return BundleInspection(kind=kind, value=value)


def inspect_bundle_source_provenance(
    source: str | Path,
    bundle: str | Path,
    *,
    expected_conversion_options: BookConversionOptions | DocumentConversionOptions | None = None,
    expected_speech_profile: SpeechReplacementProfile | None = None,
    expected_pronunciations: Mapping[str, str] | None = None,
) -> BundleSourceProvenanceInspection:
    """Compare source identity and optional effective settings with a bundle.

    Without expected conversion options, this preserves source-only inspection behavior.
    Supplying options also requires a recorded conversion identity to match. Legacy bundles
    without one are reported as unknown settings and stale, while ``replacement_safe``
    remains governed only by source kind and user-edited bundle content.
    """
    source_path = Path(source).expanduser().resolve(strict=True)
    if not source_path.is_file() or source_path.name.casefold().endswith(
        (".ssmd-bundle", ".ssmd-bundle.zip")
    ):
        raise BundleIdentityError("source provenance requires a supported source file")
    bundle_path = require_bundle_workspace_path(bundle)
    workspace = load_bundle_workspace(bundle_path)
    source_kind = inspect_bundle_source(source_path).kind

    digest = hashlib.sha256()
    with source_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    source_sha256 = digest.hexdigest()

    if workspace.kind == "book":
        value = workspace.value
        assert isinstance(value, BookWorkspace)
        bundle_source = value.book.source
        bundle_source_sha256 = value.book.source_sha256
        bundle_conversion_content_fingerprint = (
            _book_bundle.read_book_conversion_content_fingerprint(bundle_path)
        )
        current_content_fingerprint = bundle_content_fingerprint(
            "book", [(chapter.id, chapter.actual_sha256) for chapter in value.chapters]
        )
        workspace_dirty = value.dirty or (
            bundle_conversion_content_fingerprint is not None
            and current_content_fingerprint != bundle_conversion_content_fingerprint
        )
        bundle_conversion_identity = _book_bundle.read_book_conversion_identity(bundle_path)
    else:
        value = workspace.value
        assert isinstance(value, DocumentWorkspace)
        bundle_source = value.document.source
        bundle_source_sha256 = value.document.source_sha256
        bundle_conversion_identity = _document_bundle.read_document_conversion_identity(bundle_path)
        bundle_conversion_content_fingerprint = (
            _document_bundle.read_document_conversion_content_fingerprint(bundle_path)
        )
        current_content_fingerprint = bundle_content_fingerprint(
            "document", [("document-0001", value.status.actual_sha256)]
        )
        workspace_dirty = value.dirty or (
            bundle_conversion_content_fingerprint is not None
            and current_content_fingerprint != bundle_conversion_content_fingerprint
        )

    bundle_source_name = bundle_source.name
    if bundle_source_name is None and bundle_source.path is not None:
        bundle_source_name = bundle_source.path.name
    name_matches = bundle_source_name == source_path.name
    digest_matches = bundle_source_sha256 == source_sha256
    kind_matches = source_kind == workspace.kind
    source_matches = kind_matches and name_matches and digest_matches and not workspace_dirty

    expected_identity: str | None = None
    identity_state: Literal["match", "stale", "unknown"] | None = None
    if expected_conversion_options is None:
        if expected_speech_profile is not None or expected_pronunciations is not None:
            raise ValueError("expected conversion options are required for settings comparison")
    elif not kind_matches:
        identity_state = "stale"
    else:
        if not isinstance(
            expected_conversion_options, (BookConversionOptions, DocumentConversionOptions)
        ):
            raise TypeError("expected_conversion_options must be a bundle conversion options value")
        from .speech.profile import with_speech_replacement
        from .speech.profile_store import resolve_conversion_speech_profile

        selected_profile = resolve_conversion_speech_profile(
            bundle_path, expected_speech_profile
        ).profile
        requested_pronunciations: dict[str, str] = {}
        if isinstance(expected_conversion_options, BookConversionOptions):
            requested_pronunciations.update(expected_conversion_options.speech.pronunciations)
        if expected_pronunciations is not None:
            requested_pronunciations.update(expected_pronunciations)
        if expected_speech_profile is not None and requested_pronunciations:
            raise ValueError(
                "expected_speech_profile and expected pronunciations are mutually exclusive"
            )
        for surface, spoken in requested_pronunciations.items():
            selected_profile = with_speech_replacement(selected_profile, surface, spoken)
        expected_identity = conversion_identity_fingerprint(
            source_kind, expected_conversion_options, selected_profile
        )
        if bundle_conversion_identity is None:
            identity_state = "unknown"
        else:
            identity_state = "match" if bundle_conversion_identity == expected_identity else "stale"

    reasons: list[str] = []
    if not kind_matches:
        reasons.append("source kind differs from the bundle")
    if not name_matches:
        reasons.append("source filename differs from the bundle provenance")
    if not digest_matches:
        reasons.append("source content digest differs from the bundle provenance")
    if workspace_dirty:
        reasons.append("bundle contains user-edited content")
    if identity_state == "unknown":
        reasons.append("bundle has no conversion identity for requested settings")
    elif identity_state == "stale":
        reasons.append("effective conversion settings differ from bundle identity")
    settings_match = identity_state in {None, "match"}
    matches = source_matches and settings_match
    return BundleSourceProvenanceInspection(
        source=source_path,
        bundle=bundle_path,
        source_kind=source_kind,
        bundle_kind=workspace.kind,
        source_name=source_path.name,
        bundle_source_name=bundle_source_name,
        source_sha256=source_sha256,
        bundle_source_sha256=bundle_source_sha256,
        source_name_matches=name_matches,
        source_sha256_matches=digest_matches,
        state="match" if matches else "stale",
        replacement_safe=kind_matches and not workspace_dirty,
        reason="; ".join(reasons) or None,
        conversion_identity_state=identity_state,
        expected_conversion_identity=expected_identity,
        bundle_conversion_identity=bundle_conversion_identity,
    )


def convert_bundle(
    source: str | Path,
    *,
    output: str | Path | None = None,
    chapters: str = "all",
    language: str | None = None,
    metadata_overrides: Mapping[str, Any] | None = None,
    sequence_fallback_mode: SequenceFallbackMode | None = None,
    speech_semantics: Literal["freeze", "preserve"] = "freeze",
    spacy: SpacyPolicy = "off",
    pronunciations: Mapping[str, str] | None = None,
    speech_profile: SpeechReplacementProfile | None = None,
    force: bool = False,
    on_progress: ProgressCallback | None = None,
) -> BundleConversionResult:
    """Convert an EPUB or supported document and publish a canonical directory bundle."""
    from .services.bundle_conversion import convert_bundle as service_convert_bundle

    return service_convert_bundle(
        source,
        output=output,
        chapters=chapters,
        language=language,
        metadata_overrides=metadata_overrides,
        sequence_fallback_mode=sequence_fallback_mode,
        speech_semantics=speech_semantics,
        spacy=spacy,
        pronunciations=pronunciations,
        speech_profile=speech_profile,
        force=force,
        on_progress=on_progress,
    )


def load_bundle(source: str | Path) -> LoadedBundle:
    """Load and strictly validate a packed or editable bundle by manifest kind."""
    path = _require_storage_path(source)
    kind = probe_bundle_kind(path)
    value = (
        _book_bundle.load_book_bundle(path)
        if kind == "book"
        else _document_bundle.load_document_bundle(path)
    )
    return LoadedBundle(kind=kind, value=value)


def validate_bundle(source: str | Path) -> BundleKind:
    """Strictly validate a canonical directory or archive and return its kind."""
    return load_bundle(source).kind


def load_bundle_workspace(path: str | Path) -> BundleWorkspace:
    """Load current editable workspace state without rejecting dirty content."""
    root = require_bundle_workspace_path(path)
    kind = probe_bundle_kind(root)
    value = (
        _book_bundle.load_book_workspace(root)
        if kind == "book"
        else _document_bundle.load_document_workspace(root)
    )
    return BundleWorkspace(kind=kind, value=value)


def refresh_bundle_workspace(path: str | Path) -> BundleWorkspace:
    """Refresh kind-specific content digests in a canonical editable workspace."""
    root = require_bundle_workspace_path(path)
    kind = probe_bundle_kind(root)
    value = (
        _book_bundle.refresh_book_workspace(root)
        if kind == "book"
        else _document_bundle.refresh_document_workspace(root)
    )
    return BundleWorkspace(kind=kind, value=value)


def pack_bundle(workspace: str | Path, output: str | Path | None = None) -> Path:
    """Write a deterministic canonical ZIP archive from an editable workspace."""
    root = require_bundle_workspace_path(workspace)
    kind = probe_bundle_kind(root)
    from .speech.profile_store import read_workspace_speech_profile

    profile = read_workspace_speech_profile(root, missing="empty")
    assert profile is not None
    conversion_identity = (
        _book_bundle.read_book_conversion_identity(root)
        if kind == "book"
        else _document_bundle.read_document_conversion_identity(root)
    )
    destination = default_bundle_archive_path(root) if output is None else Path(output).expanduser()
    conversion_content_fingerprint = (
        _book_bundle.read_book_conversion_content_fingerprint(root)
        if kind == "book"
        else _document_bundle.read_document_conversion_content_fingerprint(root)
    )
    if not destination.name.endswith(".ssmd-bundle.zip"):
        raise BundleIdentityError("packed bundle output must end with '.ssmd-bundle.zip'")
    if destination.exists() or destination.is_symlink():
        raise BundleIdentityError(f"packed bundle output already exists: {destination}")
    if kind == "book":
        book_value = _book_bundle.load_book_bundle(root)
        return _book_bundle.write_book_bundle(
            book_value,
            destination,
            format="zip",
            speech_profile=profile,
            conversion_content_fingerprint=conversion_content_fingerprint,
            conversion_identity=conversion_identity,
        )
    document_value = _document_bundle.load_document_bundle(root)
    return _document_bundle.write_document_bundle(
        document_value,
        destination,
        format="zip",
        speech_profile=profile,
        conversion_content_fingerprint=conversion_content_fingerprint,
        conversion_identity=conversion_identity,
    )


def _generated_content_fingerprint(value: BundleValue) -> str:
    if isinstance(value, Book):
        item_digests = [
            (chapter.id, hashlib.sha256(chapter.ssmd.encode("utf-8")).hexdigest())
            for chapter in value.chapters
        ]
        return bundle_content_fingerprint("book", item_digests)
    if isinstance(value, SsmdDocument):
        content = _document_bundle._canonical_document_bytes(value.ssmd)
        item_digests = [("document-0001", hashlib.sha256(content).hexdigest())]
        return bundle_content_fingerprint("document", item_digests)
    raise TypeError("bundle value must be a Book or SsmdDocument")


def write_bundle(
    value: BundleValue,
    output: str | Path,
    *,
    overwrite: bool = False,
    speech_profile: SpeechReplacementProfile | None = None,
    conversion_identity: str | None = None,
) -> Path:
    """Write a book or document bundle to a canonical directory workspace."""
    content_fingerprint = (
        _generated_content_fingerprint(value) if conversion_identity is not None else None
    )
    destination = Path(output).expanduser()
    if not destination.name.endswith(".ssmd-bundle"):
        raise BundleIdentityError("bundle output must end with '.ssmd-bundle'")
    if speech_profile is None:
        from .speech.profile import empty_speech_profile

        selected_profile = empty_speech_profile()
    else:
        selected_profile = speech_profile
    if isinstance(value, Book):
        return _book_bundle.write_book_bundle(
            value,
            destination,
            format="directory",
            overwrite=overwrite,
            speech_profile=selected_profile,
            conversion_content_fingerprint=content_fingerprint,
            conversion_identity=conversion_identity,
        )
    if isinstance(value, SsmdDocument):
        return _document_bundle.write_document_bundle(
            value,
            destination,
            format="directory",
            overwrite=overwrite,
            speech_profile=selected_profile,
            conversion_content_fingerprint=content_fingerprint,
            conversion_identity=conversion_identity,
        )
    raise TypeError("bundle value must be a Book or SsmdDocument")


def read_current_bundle_item_bytes(source: str | Path, item_id: str) -> bytes:
    """Read current content for one chapter/document from a canonical bundle."""
    path = Path(source).expanduser()
    if path.name.endswith(".ssmd-bundle.zip"):
        loaded = load_bundle(path)
        if loaded.kind == "book":
            book = loaded.value
            assert isinstance(book, Book)
            chapter = next((item for item in book.chapters if item.id == item_id), None)
            if chapter is None:
                raise BundleIdentityError(f"{path}: item {item_id!r} is not present in the bundle")
            return chapter.ssmd.encode("utf-8")
        document = loaded.value
        assert isinstance(document, SsmdDocument)
        if item_id != "document-0001":
            raise BundleIdentityError(f"{path}: item {item_id!r} is not present in the bundle")
        return document.ssmd.encode("utf-8")

    root = require_bundle_workspace_path(path)
    workspace = load_bundle_workspace(root)
    if workspace.kind == "book":
        book_workspace = workspace.value
        assert isinstance(book_workspace, BookWorkspace)
        chapter = next(
            (chapter for chapter in book_workspace.book.chapters if chapter.id == item_id), None
        )
        if chapter is None:
            raise BundleIdentityError(f"{root}: item {item_id!r} is not present in the bundle")
        return chapter.ssmd.encode("utf-8")
    document_workspace = workspace.value
    assert isinstance(document_workspace, DocumentWorkspace)
    if item_id != "document-0001":
        raise BundleIdentityError(f"{root}: item {item_id!r} is not present in the bundle")
    return (root / document_workspace.status.path).read_bytes()


__all__ = [
    "BUNDLE_CONVERSION_IDENTITY_SCHEMA",
    "BundleConversionResult",
    "BundleInspection",
    "BundleKind",
    "BundleSourceProvenanceInspection",
    "BundleStorage",
    "BundleWorkspace",
    "LoadedBundle",
    "convert_bundle",
    "default_bundle_archive_path",
    "default_bundle_workspace_path",
    "inspect_bundle_source",
    "inspect_bundle_source_provenance",
    "load_bundle",
    "load_bundle_workspace",
    "pack_bundle",
    "probe_bundle_kind",
    "read_current_bundle_item_bytes",
    "refresh_bundle_workspace",
    "validate_bundle",
    "write_bundle",
]
