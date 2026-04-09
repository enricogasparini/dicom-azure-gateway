# Contributing

Thanks for your interest in contributing to `dicom-azure-gateway`. This
document explains the local setup and the expectations for patches.

## Local development

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install
```

Run the gateway locally (requires Azure credentials — see
[Azure Setup Guide](docs/azure-setup.md)):

```bash
export DICOM_GATEWAY_DICOMWEB_BASE_URL=https://your-workspace-service.dicom.azurehealthcareapis.com
dicom-gateway
```

## Contributions

This project is maintained by a single developer and does not accept
unsolicited pull requests. If you'd like to contribute:

1. **Open an issue first** describing the bug or feature.
2. Wait for a response — if the change is accepted, you'll be invited
   to submit a PR.
3. Fork the repo, create a feature branch off `main`, and make your
   changes.
4. CI enforces **>= 85% line coverage** — include tests.
5. Open a pull request referencing the issue. CI must pass before
   review.

## Code style

- Formatter + linter: **ruff** (100-col line length; config in
  `pyproject.toml`). The formatter is Black-compatible.
- Type checker: **mypy** (strict mode).
- Commit subject: imperative mood, <= 72 chars
  (e.g. `Fix C-MOVE status code handling`).

## Tests

- `pytest` + `pytest-cov`.
- Unit tests mock the DICOMWeb client; do **not** make real Azure calls
  in tests.
- Integration tests use a real pynetdicom SCU against the gateway SCP
  with a mocked DICOMWeb backend.
- Add a regression test with every bug fix.
- No credentials, patient data, or PHI in code or tests.

## Reporting bugs

Open a [GitHub Issue](../../issues). Include:

- Steps to reproduce
- Expected vs actual behaviour
- Gateway version and Python version
- Relevant log output (redact any patient data)

This project is maintained on a best-effort basis. There are no SLAs
for issue response or resolution times.

## Suggesting features

Open a [GitHub Issue](../../issues) with the `enhancement` label.
Describe the use case, not just the solution — it helps us understand
whether the feature fits the project's scope.

## Reporting security issues

See [`SECURITY.md`](./SECURITY.md).
