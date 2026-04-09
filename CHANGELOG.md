# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- DIMSE SCP with C-ECHO, C-STORE, C-FIND, and C-MOVE support via pynetdicom
- DICOMWeb client for Azure Health Data Services (STOW-RS, QIDO-RS, WADO-RS)
- DIMSE-to-DICOMWeb attribute and status code mapping layer
- Azure authentication via `DefaultAzureCredential` (managed identity, service principal, CLI)
- Thread-safe token caching with automatic refresh
- Configuration via environment variables with `DICOM_GATEWAY_` prefix
- Configurable C-MOVE destination registry via JSON file
- Structured JSON and plain text logging (no PHI at INFO level)
- HTTP health check endpoint (`/healthz`, `/readyz`) for container orchestration
- Docker multi-stage build with non-root user
- Docker Compose for local development
- GitHub Actions CI (lint, type check, test matrix for Python 3.11-3.13)
- GitHub Actions security scanning (pip-audit)
- GitHub Actions Docker build on release tags
- Dependabot for automated dependency updates
- Pre-commit hooks (ruff lint, ruff format, mypy, pytest)
- 95 tests with 90% code coverage
- Comprehensive documentation: Azure setup, architecture, configuration, deployment
- MIT licence and community files (CONTRIBUTING, CODE_OF_CONDUCT, SECURITY)

### Fixed

- Handle HTTP 409 Conflict in STOW-RS as success (instance already exists)
- Add requested presentation contexts for C-MOVE sub-operations (128-context limit)
