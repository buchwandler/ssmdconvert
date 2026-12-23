"""Deterministic identity for effective bundle conversion settings."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

from .bundle_identity import BundleKind
from .options import BookConversionOptions, DocumentConversionOptions, thaw_metadata

if TYPE_CHECKING:
    from .speech.profile import SpeechReplacementProfile
else:
    SpeechReplacementProfile = Any

BUNDLE_CONVERSION_IDENTITY_SCHEMA = "ssmdconvert.bundle-conversion-identity.v1"


def conversion_identity_fingerprint(
    kind: BundleKind,
    options: BookConversionOptions | DocumentConversionOptions,
    speech_profile: SpeechReplacementProfile,
) -> str:
    """Hash the normalized conversion settings and selected speech profile."""
    from .speech.profile import speech_profile_fingerprint

    common: dict[str, Any] = {
        "schema": BUNDLE_CONVERSION_IDENTITY_SCHEMA,
        "version": 1,
        "kind": kind,
        "speech_profile_fingerprint": speech_profile_fingerprint(speech_profile),
    }
    if kind == "book" and isinstance(options, BookConversionOptions):
        common["settings"] = {
            "chapters": options.chapters,
            "language": options.language,
            "metadata_overrides": thaw_metadata(options.metadata_overrides),
            "sequence_fallback_mode": options.sequence_fallback_mode,
            "speech_semantics": options.speech.mode,
            "spacy": options.speech.spacy,
        }
    elif kind == "document" and isinstance(options, DocumentConversionOptions):
        common["settings"] = {
            "language": options.language,
            "title": options.title,
            "author": options.author,
            "metadata_overrides": thaw_metadata(options.metadata_overrides),
            "sequence_fallback_mode": options.sequence_fallback_mode,
        }
    else:
        raise TypeError(f"conversion options do not match bundle kind {kind!r}")

    canonical = json.dumps(
        common,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def bundle_content_fingerprint(kind: BundleKind, item_digests: list[tuple[str, str]]) -> str:
    """Hash the ordered generated bundle content digests."""
    canonical = json.dumps(
        {
            "schema": "ssmdconvert.bundle-content-identity.v1",
            "kind": kind,
            "items": [{"id": item_id, "sha256": digest} for item_id, digest in item_digests],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
