# Security Policy

## Supported versions

Fixes are made on `main` and shipped as new tagged releases. Older
tags do not receive back-ports.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security
vulnerabilities. Instead, report them privately via GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
feature on this repository.

We take security issues seriously and will investigate reports on a
best-effort basis as soon as we're able. After triage we'll coordinate
a fix and a disclosure timeline with the reporter.

## Deployment hardening

`dicom-azure-gateway` is a DIMSE-to-DICOMWeb translator. It forwards
DICOM data between DIMSE clients and Azure Health Data Services.

When deploying in production:

- **Network segmentation**: restrict which hosts can connect to port
  11112. Only approved PACS/modalities should have access.
- **Azure RBAC**: use the principle of least privilege. Assign
  `DICOM Data Reader` if the gateway only needs C-FIND. Use
  `DICOM Data Owner` only when C-STORE or C-MOVE is required.
- **Managed identity**: use Azure managed identity in production rather
  than service principal secrets. This eliminates credential management
  entirely.
- **Logging**: treat gateway logs as sensitive — they contain DICOM UIDs
  and operation metadata. At `DEBUG` level, patient-identifying
  attributes may appear. Use `INFO` or higher in production.
- **Container security**: run the container as the provided unprivileged
  `dicom` user (default). Pin an immutable container image tag or
  digest in production.
- **No TLS on DIMSE port**: this gateway does not implement DICOM TLS.
  If TLS is required on the DIMSE port, terminate it at a network
  appliance or load balancer in front of the gateway.

## What the gateway already does

- Uses `DefaultAzureCredential` — no credentials are embedded in the
  image or source code.
- Thread-safe token caching with automatic refresh; tokens are never
  logged.
- No DICOM data is stored locally; everything is forwarded to Azure.
- Runs as a non-root user inside the provided Docker image.
- CI runs `pip-audit` for dependency vulnerability scanning.
- Dependabot is enabled for automated dependency updates.
