# Changelog

Notable user-facing changes for DocMeThis Check.

## [Unreleased]

### Added

- `decorator-policy = "conservative" | "explicit"` selects the documentary
  absence contract in TOML, Python configuration and CLI without changing Extract facts.

### Fixed

- The conservative default keeps parameter ghosts indeterminate for opaque
  decorated signatures, while preserving independent format and vocabulary checks.
- Direct `DMT-4001` findings now retain resolved propagated exceptions within the
  configured documentary depth, matching Verify instead of applying an obsolete provenance filter.
- In-memory candidate validation now rebuilds callgraph and import facts from the
  candidate source, preventing false `DMT-4002` findings after docstring line shifts.
- Deferred BASE diagnostics retain their Git source and preserve cached raw records
  while rebuilding exception facts.

## [0.1.2] - 2026-10-20

### Added

- `DMT-3013` reports a resolved value-return annotation when Extract proves that the function has no normal return path.
- Severity profiles and per-code overrides support `DMT-3013`.

## [0.1.1] - 2026-09-25

### Added

- Project-relative path exclusions.
- A diagnostic code reference.

### Changed

- Recalibrated built-in severity profiles.
- DIA output improvement.
- Configuration options now consistently use kebab-case.
- Property accessor checks can be disabled independently without disabling regular method checks.
- Extraction records are cached between workflow runs.

### Fixed

- New files are treated as having an empty regression baseline.
- Source analysis failures now cause the check to fail.
