# DICOM Gateway

A DIMSE-to-DICOMWeb gateway for [Azure Health Data Services](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/overview). Bridges legacy PACS and modalities that speak DIMSE to cloud-native DICOMWeb endpoints on Azure.

## What It Does

The gateway receives standard DICOM network operations from imaging equipment and translates them into DICOMWeb REST API calls against Azure Health Data Services:

| DIMSE Operation | DICOMWeb Translation | Description |
|---|---|---|
| C-ECHO | HTTP connectivity check | Verify the gateway can reach Azure |
| C-STORE | STOW-RS (POST) | Receive DICOM instances and forward to Azure |
| C-FIND | QIDO-RS (GET) | Translate DIMSE queries to DICOMWeb searches |
| C-MOVE | QIDO-RS + WADO-RS + C-STORE sub-op | Retrieve from Azure and forward to a destination AE |

## Features

- All four core DIMSE operations (C-ECHO, C-STORE, C-FIND, C-MOVE)
- Azure authentication via `DefaultAzureCredential` (managed identity, service principal, Azure CLI)
- Thread-safe token caching with automatic refresh
- Structured JSON or plain text logging (no PHI at INFO level)
- HTTP health check endpoint (`/healthz`, `/readyz`) for container orchestration
- Configurable C-MOVE destination registry
- Docker multi-stage build with non-root user
- 95 tests, 90% code coverage

## Quick Start

### Prerequisites

- Python 3.11+
- An Azure Health Data Services workspace with a DICOM service (see [Azure Setup Guide](docs/azure-setup.md))
- Azure credentials configured

### Install from Source

```bash
git clone https://github.com/enricogasparini/dicom-azure-gateway.git
cd dicom-azure-gateway
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Run Locally

```bash
# Authenticate with Azure (for local development)
az login

# Start the gateway
export DICOM_GATEWAY_DICOMWEB_BASE_URL=https://your-workspace-service.dicom.azurehealthcareapis.com
dicom-gateway
```

### Run with Docker

```bash
docker build -f docker/Dockerfile -t dicom-gateway .

docker run -p 11112:11112 -p 8080:8080 \
  -e DICOM_GATEWAY_DICOMWEB_BASE_URL=https://your-workspace-service.dicom.azurehealthcareapis.com \
  -e AZURE_TENANT_ID=your-tenant-id \
  -e AZURE_CLIENT_ID=your-client-id \
  -e AZURE_CLIENT_SECRET=your-client-secret \
  dicom-gateway
```

Or with docker-compose:

```bash
cp .env.example .env
# Edit .env with your values
docker compose -f docker/docker-compose.yml up
```

### Verify Connectivity

```bash
# C-ECHO — verify the gateway is running and can reach Azure
python -m pynetdicom echoscu localhost 11112

# C-STORE — send a DICOM file
python -m pynetdicom storescu localhost 11112 path/to/image.dcm

# C-FIND — query for studies
python -m pynetdicom findscu localhost 11112 \
  -k QueryRetrieveLevel=STUDY \
  -k PatientID=* \
  -k PatientName \
  -k StudyDate \
  -k StudyInstanceUID
```

## Configuration

All configuration is via environment variables with the `DICOM_GATEWAY_` prefix. See [.env.example](.env.example) for a complete template.

| Variable | Default | Description |
|---|---|---|
| `DICOM_GATEWAY_AE_TITLE` | `DICOM_GW` | DIMSE Application Entity title |
| `DICOM_GATEWAY_BIND_ADDRESS` | `0.0.0.0` | Address to bind the SCP listener |
| `DICOM_GATEWAY_BIND_PORT` | `11112` | Port for DIMSE SCP |
| `DICOM_GATEWAY_MAX_PDU_SIZE` | `0` | Maximum PDU size (0 = unlimited) |
| `DICOM_GATEWAY_DICOMWEB_BASE_URL` | *(required)* | Azure DICOM service URL |
| `DICOM_GATEWAY_DICOMWEB_API_VERSION` | `v2` | DICOMWeb API version |
| `DICOM_GATEWAY_MOVE_DESTINATIONS_FILE` | *(none)* | Path to C-MOVE destinations JSON |
| `DICOM_GATEWAY_LOG_LEVEL` | `INFO` | Logging level |
| `DICOM_GATEWAY_LOG_FORMAT` | `json` | `json` or `text` |
| `DICOM_GATEWAY_HEALTH_ENABLED` | `true` | Enable HTTP health endpoint |
| `DICOM_GATEWAY_HEALTH_PORT` | `8080` | Health endpoint port |
| `DICOM_GATEWAY_HTTP_TIMEOUT` | `30.0` | HTTP timeout in seconds |
| `DICOM_GATEWAY_HTTP_MAX_RETRIES` | `3` | HTTP retry count |

Azure authentication uses standard `AZURE_*` environment variables via `DefaultAzureCredential`. See [Configuration Guide](docs/configuration.md) for details.

## C-MOVE Destinations

To use C-MOVE, create a JSON file mapping AE titles to network addresses:

```json
{
  "PACS_DEST": {"host": "192.168.1.100", "port": 11112},
  "WORKSTATION": {"host": "10.0.0.50", "port": 104}
}
```

Set `DICOM_GATEWAY_MOVE_DESTINATIONS_FILE` to the path of this file. For Docker, mount it as a volume.

## Architecture

```
DIMSE SCU (PACS / Modality)
        |
        v
+---------------------------+
|     DIMSE SCP Layer       |  pynetdicom event handlers
|  (C-ECHO/STORE/FIND/MOVE)|
+---------------------------+
|     Mapping Layer         |  DICOM attributes <-> QIDO-RS params
|                           |  HTTP status <-> DICOM status codes
+---------------------------+
|     DICOMWeb Client       |  httpx (thread-safe) + Azure auth
|  (STOW/QIDO/WADO-RS)     |
+---------------------------+
        |
        v
Azure Health Data Services DICOM (DICOMWeb v2)
```

See [Architecture Guide](docs/architecture.md) for details on each layer.

## Documentation

- [Azure Setup Guide](docs/azure-setup.md) -- setting up Azure Health Data Services for use with this gateway
- [Architecture Guide](docs/architecture.md) -- how the gateway is structured
- [Configuration Guide](docs/configuration.md) -- all configuration options in detail
- [Deployment Guide](docs/deployment.md) -- running in production with Docker and Kubernetes

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Install pre-commit hooks (runs ruff, mypy, pytest on every commit)
pre-commit install

# Run linting and formatting
ruff check src/ tests/
ruff format src/ tests/

# Run type checking
mypy src/

# Run tests with coverage
pytest --cov=dicom_gateway --cov-report=term-missing

# Run all checks (same as pre-commit)
pre-commit run --all-files
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## Licence

[MIT](LICENSE)
