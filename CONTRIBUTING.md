# Contributing

Thank you for your interest in contributing to DICOM Gateway.

## Getting Started

1. Fork the repository
2. Clone your fork: `git clone https://github.com/your-username/dicom-azure-gateway.git`
3. Create a virtual environment and install dependencies:
   ```bash
   cd dicom-azure-gateway
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```
4. Install pre-commit hooks:
   ```bash
   pre-commit install
   ```
5. Create a branch: `git checkout -b feature/your-feature`

## Development Workflow

1. Make your changes
2. Commit -- pre-commit hooks will automatically run:
   - **ruff** lint and format checks
   - **mypy** type checking
   - **pytest** with 85% coverage enforcement
3. If hooks fail, fix the issues and commit again
4. Push to your fork and open a pull request

## Running Checks Manually

```bash
# Lint
ruff check src/ tests/

# Format
ruff format src/ tests/

# Type check
mypy src/

# Tests with coverage
pytest --cov=dicom_gateway --cov-report=term-missing --cov-fail-under=85

# All checks at once (same as pre-commit)
pre-commit run --all-files
```

## Code Standards

- Python 3.11+ with type annotations
- All code must pass ruff, mypy (strict mode), and tests
- New features require tests with reasonable coverage
- Follow existing patterns in the codebase
- No credentials, patient data, or PHI in code or tests
- UK English in documentation

## Project Structure

```
src/dicom_gateway/
  scp/          # DIMSE SCP event handlers (one per operation)
  dicomweb/     # DICOMWeb client layer (Azure implementation)
  mapping/      # Pure functions: DICOM attrs <-> QIDO params, status codes
  server.py     # AE setup and lifecycle orchestration
  config.py     # Environment variable configuration
  health.py     # HTTP health check endpoint
  logging.py    # Structured logging setup
```

See [Architecture Guide](docs/architecture.md) for detailed design documentation.

## Testing

- **Unit tests** (`tests/unit/`): Each module tested in isolation. Mapping layer tests are pure (no mocks). Handler tests mock the DICOMWeb client.
- **Integration tests** (`tests/integration/`): Real pynetdicom SCU connecting to a gateway SCP with a mocked DICOMWeb backend.
- **Fixtures** (`tests/conftest.py`): Shared fixtures including synthetic DICOM datasets (no real patient data) and mock clients.

## Reporting Issues

- Use GitHub Issues
- Include steps to reproduce, expected behaviour, and actual behaviour
- For security vulnerabilities, see [SECURITY.md](SECURITY.md)

## Pull Requests

- Keep PRs focused -- one feature or fix per PR
- Update tests and documentation as needed
- Ensure pre-commit hooks pass before requesting review
