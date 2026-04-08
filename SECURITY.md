# Security Policy

## Supported Versions

| Version | Supported          |
|---------|--------------------|
| 0.x     | Current development |

## Reporting a Vulnerability

If you discover a security vulnerability in this project, please report it
responsibly.

**Do not open a public GitHub issue for security vulnerabilities.**

Instead, please report vulnerabilities via GitHub's private vulnerability
reporting feature on this repository, or contact the maintainers directly.

## Security Design

This project is designed with the following security principles:

- **No embedded credentials**: All authentication is handled via Azure
  `DefaultAzureCredential`, supporting managed identity, environment variables,
  and Azure CLI. No secrets are stored in code or configuration files.
- **No PHI in logs**: Patient-identifying attributes are only logged at DEBUG
  level. Production deployments should use INFO or higher.
- **Container security**: The Docker image runs as a non-root user with a
  minimal base image.
- **Dependency scanning**: CI runs `pip-audit` to check for known
  vulnerabilities in dependencies. Dependabot is enabled for automated updates.

## Dependency Management

This project uses Dependabot for automated dependency updates and `pip-audit`
in CI for vulnerability scanning.
