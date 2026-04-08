# Contributing

Thank you for your interest in contributing to DICOM Gateway.

## Getting Started

1. Fork the repository
2. Clone your fork: `git clone https://github.com/your-username/dicom-azure-gateway.git`
3. Create a branch: `git checkout -b feature/your-feature`
4. Install development dependencies: `pip install -e ".[dev]"`
5. Install pre-commit hooks: `pre-commit install`

## Development Workflow

1. Make your changes
2. Run the linter: `ruff check src/ tests/`
3. Run the formatter: `ruff format src/ tests/`
4. Run type checking: `mypy src/`
5. Run tests: `pytest --cov=dicom_gateway`
6. Commit your changes with a clear message
7. Push to your fork and open a pull request

## Code Standards

- Python 3.11+ with type annotations
- All code must pass `ruff`, `mypy --strict`, and tests
- New features require tests with reasonable coverage
- Follow existing patterns in the codebase
- No credentials, patient data, or PHI in code or tests

## Reporting Issues

- Use GitHub Issues
- Include steps to reproduce, expected behaviour, and actual behaviour
- For security vulnerabilities, see [SECURITY.md](SECURITY.md)

## Pull Requests

- Keep PRs focused -- one feature or fix per PR
- Update tests and documentation as needed
- Ensure CI passes before requesting review
