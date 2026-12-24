---
type: how-to
audience: Developers who want to report a bug, suggest a feature or contribute a change
---

# Contributing

Thanks for your interest in contributing to `dicom-azure-gateway`. This document explains the local setup and the expectations for patches.

## Local development

You need Python 3.11 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install
```

Running the gateway locally needs Azure credentials, which [Azure setup](docs/azure-setup.md) explains:

```bash
export DICOM_GATEWAY_DICOMWEB_BASE_URL=https://your-workspace-service.dicom.azurehealthcareapis.com
dicom-gateway
```

## Contributions

A single developer maintains this project and does not accept unsolicited pull requests. To contribute:

1. **Open an issue first** describing the bug or feature.
2. Wait for a response. If the maintainer accepts the change, they will invite you to submit a pull request.
3. Fork the repository, create a feature branch off `main`, and make your changes.
4. Include tests, because CI enforces **at least 85% line coverage**.
5. Open a pull request referencing the issue. CI must pass before review.

## Continuous integration

GitHub Actions runs three workflows:

| Workflow | Runs on | What it does |
|---|---|---|
| `ci.yml` | Pushes and pull requests to `main` | Runs ruff and mypy on Python 3.12, and the tests on Python 3.11, 3.12 and 3.13. Also runs the tests with the oldest dependency versions that `pyproject.toml` allows |
| `security.yml` | Pushes and pull requests to `main`, and Mondays at 06:00 UTC | Runs `pip-audit` |
| `docker.yml` | Tags that start with `v` | Runs the `ci.yml` jobs, then builds the image and pushes it to `ghcr.io` under the tag name and `latest` |

## Code style

- The formatter and linter is **ruff**, with a 100-column line length and its configuration in `pyproject.toml`. The formatter is Black-compatible.
- The type checker is **mypy** in strict mode.
- Commit subjects use the imperative mood, in 72 characters at most, such as `Fix C-MOVE status code handling`.

## Tests

- Run the tests with `pytest` and `pytest-cov`.
- Unit tests mock the DICOMWeb client. Do not make real Azure calls in tests.
- Integration tests use a real pynetdicom SCU against the gateway SCP, with a mocked DICOMWeb client or the fake server in `tests/integration/fake_dicomweb.py`. Run them alone with `pytest -m integration`.
- Add a regression test with every bug fix.
- Keep credentials, patient data and PHI (protected health information) out of code and tests.

## Reporting bugs

Open a [GitHub issue](../../issues). Include:

- Steps to reproduce
- Expected and actual behaviour
- Gateway version and Python version
- Relevant log output, with any patient data redacted

The maintainer works on this project on a best-effort basis. There are no SLAs for issue response or resolution times.

## Suggesting features

Open a [GitHub issue](../../issues) with the `enhancement` label. Describe the use case as well as the solution, because it helps us understand whether the feature fits the project's scope.

## Reporting security issues

Follow the [security policy](./SECURITY.md).
