# Configuration Guide

All gateway configuration is via environment variables. No configuration files are required beyond the optional C-MOVE destinations JSON.

## Environment Variables

### Gateway Settings

All gateway-specific variables use the `DICOM_GATEWAY_` prefix.

| Variable | Default | Description |
|---|---|---|
| `DICOM_GATEWAY_AE_TITLE` | `DICOM_GW` | The DIMSE Application Entity title. This is the name that DIMSE clients use to address the gateway. |
| `DICOM_GATEWAY_BIND_ADDRESS` | `0.0.0.0` | Network interface to bind the SCP listener. Use `0.0.0.0` for all interfaces or `127.0.0.1` for localhost only. |
| `DICOM_GATEWAY_BIND_PORT` | `11112` | TCP port for the DIMSE SCP listener. The traditional DICOM port is 104 (requires root), 11112 is the common unprivileged alternative. |
| `DICOM_GATEWAY_MAX_PDU_SIZE` | `0` | Maximum Protocol Data Unit size in bytes. `0` means unlimited, which is recommended for performance. |
| `DICOM_GATEWAY_DICOMWEB_BASE_URL` | *(required)* | The Azure DICOM service URL, e.g. `https://workspace-service.dicom.azurehealthcareapis.com`. |
| `DICOM_GATEWAY_DICOMWEB_API_VERSION` | `v2` | DICOMWeb API version. Azure currently supports `v1` and `v2`. Use `v2` unless you have a specific reason not to. |
| `DICOM_GATEWAY_AZURE_TOKEN_AUDIENCE` | `https://dicom.healthcareapis.azure.com` | Token scope audience for Azure authentication. This is the same for all Azure DICOM instances. |
| `DICOM_GATEWAY_MOVE_DESTINATIONS_FILE` | *(none)* | Path to a JSON file defining C-MOVE destination AE titles and their network addresses. Required for C-MOVE support. |
| `DICOM_GATEWAY_LOG_LEVEL` | `INFO` | Logging level: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. |
| `DICOM_GATEWAY_LOG_FORMAT` | `json` | Log output format: `json` for structured log aggregation, `text` for human-readable local development. |
| `DICOM_GATEWAY_HEALTH_ENABLED` | `true` | Whether to start the HTTP health check endpoint. |
| `DICOM_GATEWAY_HEALTH_PORT` | `8080` | TCP port for the health check HTTP endpoint. |
| `DICOM_GATEWAY_HTTP_TIMEOUT` | `30.0` | HTTP request timeout in seconds for DICOMWeb API calls. |
| `DICOM_GATEWAY_HTTP_MAX_RETRIES` | `3` | Number of automatic retries for failed HTTP requests. |

### Azure Authentication

Azure authentication is handled by `DefaultAzureCredential` from the Azure Identity SDK. The credential chain tries the following in order:

1. **Environment variables** (`AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`)
2. **Workload Identity** (Kubernetes)
3. **Managed Identity** (Azure VMs, Container Instances, AKS)
4. **Azure CLI** (`az login`)
5. **Azure PowerShell**
6. **Azure Developer CLI** (`azd auth login`)

For **local development**, use `az login` -- no environment variables needed.

For **containers and CI**, set the service principal variables:

| Variable | Description |
|---|---|
| `AZURE_TENANT_ID` | Azure AD tenant ID |
| `AZURE_CLIENT_ID` | Service principal application (client) ID |
| `AZURE_CLIENT_SECRET` | Service principal password/secret |

For **Azure-hosted production**, use managed identity -- no variables needed. See the [Azure Setup Guide](azure-setup.md) for details.

## C-MOVE Destinations

The C-MOVE operation needs to know where to forward retrieved instances. This is configured via a JSON file referenced by `DICOM_GATEWAY_MOVE_DESTINATIONS_FILE`.

### Format

```json
{
  "PACS_DEST": {"host": "192.168.1.100", "port": 11112},
  "WORKSTATION_1": {"host": "10.0.0.50", "port": 104},
  "RESEARCH_SCP": {"host": "research.example.com", "port": 11112}
}
```

Each key is the AE title that DIMSE clients will specify as the move destination. The `host` and `port` define where the gateway will open a sub-association to C-STORE the retrieved instances.

### Docker

When running in Docker, mount the destinations file as a volume:

```bash
docker run \
  -v /path/to/move_destinations.json:/etc/dicom-gateway/move_destinations.json:ro \
  -e DICOM_GATEWAY_MOVE_DESTINATIONS_FILE=/etc/dicom-gateway/move_destinations.json \
  dicom-gateway
```

### Without C-MOVE

If you only need C-ECHO, C-STORE, and C-FIND, you do not need to configure a destinations file. C-MOVE requests to unknown destinations will return a DICOM failure status.

## Logging

### JSON Format (Default)

Structured JSON lines suitable for log aggregation services (e.g. Azure Monitor, Datadog, ELK):

```json
{"timestamp": "2026-04-09T13:41:15", "name": "dicom_gateway.scp.store", "level": "INFO", "message": "STOW-RS completed for 1.2.3.4.5 (HTTP 202)", "operation": "C-STORE", "sop_instance_uid": "1.2.3.4.5", "stow_status": 202}
```

### Text Format

Human-readable output for local development:

```
2026-04-09T13:41:15 [INFO] dicom_gateway.scp.store: STOW-RS completed for 1.2.3.4.5 (HTTP 202)
```

### PHI Considerations

At `INFO` level and below, no patient-identifying attributes (PatientID, PatientName, etc.) are logged. Only DICOM UIDs, operation types, and HTTP status codes appear. At `DEBUG` level, additional DICOM attributes may be logged for troubleshooting. Production deployments should use `INFO` or higher.

## Health Endpoint

When enabled (`DICOM_GATEWAY_HEALTH_ENABLED=true`), the gateway exposes two HTTP endpoints on `DICOM_GATEWAY_HEALTH_PORT`:

| Endpoint | Response | Description |
|---|---|---|
| `GET /healthz` | `200 {"status": "ok"}` | Liveness probe. Always returns 200 if the process is running. |
| `GET /readyz` | `200 {"status": "ready"}` or `503 {"status": "not ready"}` | Readiness probe. Returns 200 if the SCP server is accepting associations. |

These are designed for Kubernetes liveness and readiness probes:

```yaml
livenessProbe:
  httpGet:
    path: /healthz
    port: 8080
readinessProbe:
  httpGet:
    path: /readyz
    port: 8080
```
