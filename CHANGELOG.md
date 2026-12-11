# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Release pipeline publishing multi-arch (amd64/arm64) Docker images to GHCR.
- Backend skeleton: configuration, structured logging, error envelope, health endpoint.
- SQLite database layer with automatic Alembic migrations.
- Media-type-agnostic domain model (media, units, library entries, progress).
- CI: lint, strict typing, tests with a 90% coverage floor on Python 3.12/3.13, wheel
  packaging check, Docker image smoke test, and a single `CI passed` gate.
- Dependabot for Actions, backend dependencies, Docker and (later) npm.

### Changed

- Releases now run the full CI workflow first and only publish if it passes.

[Unreleased]: https://github.com/JeroenLam/LumTracker/compare/HEAD...HEAD
