# DICOM Gateway

A DIMSE-to-DICOMWeb gateway for Azure Health Data Services. Bridges legacy PACS and modalities that speak DIMSE (C-ECHO, C-STORE, C-FIND, C-MOVE) to cloud-native DICOMWeb endpoints (STOW-RS, QIDO-RS, WADO-RS).

## Features

- **C-ECHO** -- verification / connectivity check
- **C-STORE** -- receive DICOM instances and forward to Azure via STOW-RS
- **C-FIND** -- translate DIMSE queries to QIDO-RS searches
- **C-MOVE** -- retrieve instances via WADO-RS and forward to destination AE
- Azure authentication via `DefaultAzureCredential` (managed identity, service principal, CLI)
- Structured JSON logging
- Health check endpoint for container orchestration
- Fully configurable via environment variables

## Quick Start

### Prerequisites

- Python 3.11+
- An Azure Health Data Services workspace with a DICOM service
- Azure credentials configured (see [Configuration](#configuration))

### Installation

```bash
pip install dicom-gateway
```

Or install from source:

```bash
git clone https://github.com/enricogasparini/dicom-azure-gateway.git
cd dicom-azure-gateway
pip install -e ".[dev]"
```

### Running

```bash
export DICOM_GATEWAY_DICOMWEB_BASE_URL=https://your-workspace-service.dicom.azurehealthcareapis.com
dicom-gateway
```

Or with Docker:

```bash
docker compose -f docker/docker-compose.yml up
```

### Verify Connectivity

```bash
python -m pynetdicom echoscu localhost 11112
```

## Configuration

All configuration is via environment variables with the `DICOM_GATEWAY_` prefix. See [.env.example](.env.example) for the full list.

| Variable | Default | Description |
|---|---|---|
| `DICOM_GATEWAY_AE_TITLE` | `DICOM_GW` | DIMSE Application Entity title |
| `DICOM_GATEWAY_BIND_ADDRESS` | `0.0.0.0` | Address to bind the SCP listener |
| `DICOM_GATEWAY_BIND_PORT` | `11112` | Port for DIMSE SCP |
| `DICOM_GATEWAY_DICOMWEB_BASE_URL` | *(required)* | Azure DICOM service URL |
| `DICOM_GATEWAY_LOG_LEVEL` | `INFO` | Logging level |
| `DICOM_GATEWAY_LOG_FORMAT` | `json` | `json` or `text` |
| `DICOM_GATEWAY_HEALTH_PORT` | `8080` | Health endpoint port |

Azure authentication uses `DefaultAzureCredential` from the Azure Identity SDK. For local development, run `az login`. For production, use managed identity.

## Architecture

```
DIMSE SCU (PACS/Modality)
        |
        v
┌─────────────────────────┐
│   DIMSE SCP Layer       │  pynetdicom event handlers
│   (C-ECHO/STORE/FIND/   │
│    MOVE)                 │
├─────────────────────────┤
│   Mapping Layer         │  DICOM attributes <-> query params
│                         │  HTTP status <-> DICOM status
├─────────────────────────┤
│   DICOMWeb Client       │  httpx + Azure auth
│   (STOW/QIDO/WADO-RS)  │
└─────────────────────────┘
        |
        v
Azure Health Data Services DICOM
```

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Run linting
ruff check src/ tests/
ruff format --check src/ tests/

# Run type checking
mypy src/

# Run tests
pytest

# Run tests with coverage
pytest --cov=dicom_gateway --cov-report=term-missing
```

## Licence

[MIT](LICENSE)
