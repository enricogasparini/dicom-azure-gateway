---
type: reference
audience: Operators and developers looking up a gateway setting, log format or health endpoint
---

# Configuration reference

Environment variables hold all the gateway configuration. The only configuration file is the optional JSON file of C-MOVE destinations.

## Gateway settings

Every variable that belongs to the gateway starts with `DICOM_GATEWAY_`.

| Variable | Default | Description |
|---|---|---|
| `DICOM_GATEWAY_AE_TITLE` | `DICOM_GW` | The DIMSE Application Entity (AE) title. DIMSE clients use this name to address the gateway, which does not check it. |
| `DICOM_GATEWAY_BIND_ADDRESS` | `0.0.0.0` | Network interface for the SCP listener. Use `0.0.0.0` for all interfaces or `127.0.0.1` for localhost only. |
| `DICOM_GATEWAY_BIND_PORT` | `11112` | TCP port for the DIMSE SCP listener. The traditional DICOM port is 104, which needs root. 11112 is the common unprivileged alternative. |
| `DICOM_GATEWAY_MAX_PDU_SIZE` | `65536` | Largest Protocol Data Unit (PDU) that the gateway accepts, in bytes. `0` means unlimited, which can use four times as much [memory](deployment.md#memory). |
| `DICOM_GATEWAY_DICOMWEB_BASE_URL` | None, required | The Azure DICOM service URL, such as `https://workspace-service.dicom.azurehealthcareapis.com`. |
| `DICOM_GATEWAY_DICOMWEB_API_VERSION` | `v2` | DICOMWeb API version. Azure currently supports `v1` and `v2`. Use `v2` unless you have a specific reason not to. |
| `DICOM_GATEWAY_AZURE_TOKEN_AUDIENCE` | `https://dicom.healthcareapis.azure.com` | Token audience for Azure authentication. It is the same for every Azure Health Data Services DICOM instance, in any region or subscription. You should not need to change it unless Microsoft changes the service. |
| `DICOM_GATEWAY_MOVE_DESTINATIONS_FILE` | None | Path to the JSON file of [C-MOVE destinations](#c-move-destinations). C-MOVE needs it. |
| `DICOM_GATEWAY_LOG_LEVEL` | `INFO` | Logging level: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. An unknown level counts as `INFO`. |
| `DICOM_GATEWAY_LOG_FORMAT` | `json` | `json` for structured log aggregation. Any other value, such as `text`, gives readable lines for local development. |
| `DICOM_GATEWAY_HEALTH_ENABLED` | `true` | Whether to start the HTTP health endpoint. `true`, `1` and `yes` turn it on, in any case. Any other value turns it off. |
| `DICOM_GATEWAY_HEALTH_PORT` | `8080` | TCP port for the health endpoint. |
| `DICOM_GATEWAY_HTTP_TIMEOUT` | `30.0` | HTTP timeout in seconds for DICOMWeb API calls. |
| `DICOM_GATEWAY_HTTP_MAX_RETRIES` | `3` | Number of times to retry a connection that fails to open. If Azure answers with an error, the gateway reports the failure without a retry. |
| `DICOM_GATEWAY_SHUTDOWN_TIMEOUT` | `20.0` | Seconds that a [shutdown](#shutdown) waits for open associations to end. |

The gateway reads its environment only at startup, and does not read a `.env` file itself. Docker Compose loads that file for the container.

## Shutdown

On `SIGTERM` or `SIGINT`, the gateway stops in this order:

1. It closes the DICOM port, and `/readyz` answers 503.
2. It waits for open associations to end, for up to `DICOM_GATEWAY_SHUTDOWN_TIMEOUT` seconds. Transfers on them continue as normal.
3. It aborts the associations that remain, so each sender knows that its transfer did not finish.
4. It waits up to 5 seconds for requests to Azure to end, then closes its HTTP client and exits with code 0. If a request is still open, it exits with code 1.

The whole sequence takes at most 26 seconds with the default, which fits the 30 seconds that Kubernetes allows. If you raise the setting, set `terminationGracePeriodSeconds` at least 10 seconds higher. Docker allows only 10 seconds unless you set `--stop-timeout`, or `stop_grace_period` in Compose.

## Azure authentication

`DefaultAzureCredential` from the Azure Identity SDK handles Azure authentication. Its credential chain includes these sources, in this order:

1. Environment variables (`AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`)
2. Workload identity (Kubernetes)
3. Managed identity (Azure VMs, Container Instances, AKS)
4. Azure CLI (`az login`)
5. Azure PowerShell
6. Azure Developer CLI (`azd auth login`)

Choose the source that suits where the gateway runs:

| Where | What to use |
|---|---|
| Local development | `az login`, with no environment variables |
| Containers and CI | The service principal variables below |
| Production on Azure | Managed identity, with no variables, as [Azure setup](azure-setup.md#use-managed-identity-azure-hosted-production) describes |

| Variable | Description |
|---|---|
| `AZURE_TENANT_ID` | Microsoft Entra tenant ID |
| `AZURE_CLIENT_ID` | Service principal application (client) ID |
| `AZURE_CLIENT_SECRET` | Service principal password or secret |

## C-MOVE destinations

The JSON file in `DICOM_GATEWAY_MOVE_DESTINATIONS_FILE` tells C-MOVE where to forward the instances it retrieves:

```json
{
  "PACS_DEST": {"host": "192.168.1.100", "port": 11112},
  "WORKSTATION_1": {"host": "10.0.0.50", "port": 104},
  "RESEARCH_SCP": {"host": "research.example.com", "port": 11112}
}
```

Each key is the AE title that DIMSE clients give as the move destination. The gateway opens a sub-association to that `host` and `port`, and sends the instances by C-STORE.

C-ECHO, C-STORE and C-FIND do not need the file. A C-MOVE to an unknown destination returns a DICOM failure status. If the path is wrong, the gateway still starts, with no destinations and no warning.

## Logging

The gateway writes its logs to standard output.

### JSON format

The default is one JSON object per line, which suits log aggregation services such as Azure Monitor, Datadog or ELK:

```json
{"timestamp": "2026-04-09 13:41:15,000", "name": "dicom_gateway.scp.store", "level": "INFO", "message": "STOW-RS completed for 1.2.3.4.5 (HTTP 202)", "operation": "C-STORE", "sop_instance_uid": "1.2.3.4.5", "stow_status": 202}
```

### Text format

Text output is easier to read in local development:

```
2026-04-09T13:41:15 [INFO] dicom_gateway.scp.store: STOW-RS completed for 1.2.3.4.5 (HTTP 202)
```

### Log output that nothing reads

Transfers continue when nothing reads the log output, such as when a log collector stops. Once the pipe is full, one log line waits up to a second for space. The gateway then drops lines until there is space again.

The gateway reports the loss in a warning as soon as it can write again. In JSON format, the field `dropped_lines` holds the number:

```json
{"timestamp": "2026-04-09 13:41:15,000", "name": "dicom_gateway.logging", "level": "WARNING", "message": "Dropped 42 log lines, because nothing read the log output", "dropped_lines": 42}
```

If the gateway stops before anything reads the log again, it cannot report the lines that it dropped. An exit loses nothing else, because no line waits in memory.

On Windows, the gateway waits for the reader instead and drops nothing.

### Logs and patient data

The log identifies instances, so treat it as sensitive.

| Level | What the gateway writes |
|---|---|
| `DEBUG` | Nothing beyond `INFO` in the current code |
| `INFO` | Operation types, AE titles, SOP instance UIDs, query levels, instance counts and HTTP status codes |
| `WARNING` | Refused queries and moves, with the name of the attribute but not its value. Storage contexts that the gateway refused, with the calling AE title, and transfer syntaxes that a move could not offer. Unknown move destinations, instances that a move left out or a destination refused, empty datasets, instances with another SOP class than the request, stores with a warning and the number of dropped log lines |
| `ERROR` | Failures, with a stack trace. For an unexpected error, the log gives its type and location but not its text, which could hold patient data |

A failed search logs the HTTP status or the type of error. It leaves out the search URL, because the URL holds query values such as `PatientID` and `PatientName`.

Libraries that the gateway uses would also write these values, so it turns their output off at every level:

- `httpx` logs the URL of each request.
- `pydicom` writes a warning to standard error that quotes any value it finds invalid. The gateway also turns off the check behind it, so a malformed value passes through without a warning.
- `pynetdicom` logs each query and result at `INFO`. The gateway shows only its warnings and errors, such as a destination that refuses an association. If the text of one could hold patient data, the log gives its place in the code and its type instead.

A Python program that embeds the gateway keeps all three, unless it calls `configure_logging()`. Such a program should set the `pynetdicom` logger above `INFO`.

Version 0.1.0 did log that URL when Azure rejected a search. Restrict access to any logs that you kept from it, because they can hold protected health information (PHI).

Production deployments should use `INFO` or higher, because a later version may log more DICOM attributes at `DEBUG`.

## Health endpoint

The health endpoint listens on all interfaces, on `DICOM_GATEWAY_HEALTH_PORT`:

| Endpoint | Response | Description |
|---|---|---|
| `GET /healthz` | `200 {"status": "ok"}` | Liveness. It always returns 200 if the process is running. |
| `GET /readyz` | `200 {"status": "ready"}` | Readiness, while the DIMSE server is running. |
| `GET /readyz` | `503 {"status": "not ready"}` | The DIMSE server has not started, or has stopped. |
| Any other path | `404 {"error": "not found"}` | None |

Use the two endpoints as Kubernetes probes:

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

In version 0.1.0, `/readyz` always answers 503 under the normal start command. With that version, probe the DIMSE port over TCP, as the [deployment manifest](deployment.md#deployment-manifest) does.

Each connection has its own thread, and the endpoint closes one that sends nothing for 5 seconds. An idle connection cannot hold up a probe.

Neither endpoint checks Azure. Use a C-ECHO for that.
