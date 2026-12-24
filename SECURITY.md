---
type: reference
audience: Security researchers reporting a vulnerability, and operators hardening a production deployment
---

# Security policy

## Supported versions

The maintainer makes fixes on `main` and releases them under new tags. Older tags do not receive back-ports.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities. Instead, report them privately through GitHub's [private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability) feature on this repository.

We take security issues seriously and will investigate reports on a best-effort basis as soon as we're able. After triage we'll coordinate a fix and a disclosure timeline with the reporter.

## Deployment hardening

`dicom-azure-gateway` is a DIMSE-to-DICOMWeb translator. It forwards DICOM data between DIMSE clients and Azure Health Data Services.

Apply these controls when you deploy to production:

| Area | What to do |
|---|---|
| Network segmentation | Restrict which hosts can connect to port 11112. Only approved PACS and modalities should have access. |
| AE titles | Do not rely on them for access control. The gateway accepts any calling AE title, and any called AE title. |
| C-MOVE destinations | List only destinations that may receive patient images. Any host that can reach port 11112 can start a move to any of them. |
| Health port | Restrict access to port 8080. The health endpoint has no authentication and listens on all interfaces, whatever `DICOM_GATEWAY_BIND_ADDRESS` says. Its limit of 5 seconds applies to each read, so a client that sends slowly can hold a thread for longer. |
| Azure RBAC | Use the principle of least privilege. Assign `DICOM Data Reader` if the gateway only needs C-FIND and C-MOVE, which only read. Use `DICOM Data Owner` only when it needs C-STORE. |
| Managed identity | Use Azure managed identity in production, not service principal secrets. This removes credential management entirely. |
| Logging | Treat gateway logs as sensitive. They contain DICOM UIDs and operation metadata. A failed search logs its status or error type, without the query values. [Logs and patient data](docs/configuration.md#logs-and-patient-data) explains what each level writes. Use `INFO` or higher in production. |
| Container security | Run the container as the provided unprivileged `dicom` user, which is the default. Pin an immutable container image tag or digest in production. |
| TLS on the DIMSE port | The gateway does not support DICOM TLS. If you need TLS on the DIMSE port, end the TLS connection at a network appliance or load balancer in front of the gateway. |

## What the gateway already does

- It uses `DefaultAzureCredential`, so neither the image nor the source code holds credentials.
- It refuses a C-MOVE whose keys do not name the patient, study, series or instance to send, and checks each instance found against those keys.
- It caches tokens safely across threads, refreshes them automatically and never logs them.
- It stores no DICOM data locally, and forwards everything to Azure.
- It runs as a non-root user inside the provided Docker image.
- CI runs `pip-audit` to scan dependencies for vulnerabilities, on every push and pull request to `main` and every Monday.
- Dependabot proposes dependency updates each week.
