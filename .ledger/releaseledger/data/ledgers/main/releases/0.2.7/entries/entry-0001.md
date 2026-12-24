---
schema_version: 2
object_type: release_entry
versioning:
  schema_version: 1
  revision: 1
entry_id: entry-0001
release_version: 0.2.7
kind: added
summary:
  Added settings-aware bundle reuse inspection and preserved edit protection
  after workspace refresh
status: accepted
audience: null
scopes: []
source_refs:
  - git:be38306b1624f2bc5f98a0f808e2ba9d855c4b56
paths:
  - .ledger/conceptledger/.ledger-project.toml
  - .ledger/conceptledger/config.toml
  - .ledger/ledger.toml
  - .ledger/planledger/.ledger-project.toml
  - .ledger/planledger/config.toml
  - docs/bundle-format.md
  - docs/bundles.md
  - ssmdconvert/__init__.py
  - ssmdconvert/_book_bundle.py
  - ssmdconvert/_document_bundle.py
  - ssmdconvert/bundle.py
  - ssmdconvert/conversion_identity.py
  - ssmdconvert/services/bundle_conversion.py
  - tests/test_bundle_source_provenance.py
  - tests/test_speech_freeze_integration.py
  - tests/test_speech_preparation.py
  - tests/test_speech_profile.py
issues: []
prs: []
sources:
  - git:be38306b1624f2bc5f98a0f808e2ba9d855c4b56
contributors:
  - "@holgern"
breaking: false
internal: false
order: 1
---
