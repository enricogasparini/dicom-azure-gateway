<!--
type: explanation
audience: Integration engineers deciding whether to use the gateway, who then install it or open the right guide
-->

# DICOM Gateway

This DIMSE-to-DICOMWeb gateway for [Azure Health Data Services](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/overview) connects legacy PACS (medical image archives) and modalities (scanners) to the DICOM service on Azure.

That older equipment speaks DIMSE, the DICOM network protocol. The Azure service speaks DICOMWeb, the REST equivalent, so the gateway translates between the two. The [glossary](docs/dicom-behaviour.md#glossary) explains the DICOM terms.

## Operations

The gateway receives standard DICOM network operations from imaging equipment and translates them into DICOMWeb REST API calls:

| DIMSE operation | DICOMWeb translation | Description |
|---|---|---|
| C-ECHO | QIDO-RS search limited to one study | Check that the gateway can reach Azure |
| C-STORE | STOW-RS (POST) | Receive DICOM instances and forward them to Azure |
| C-FIND | QIDO-RS (GET) | Translate DIMSE queries to DICOMWeb searches |
| C-MOVE | QIDO-RS, WADO-RS and a C-STORE sub-operation | Retrieve from Azure and forward to a destination AE |

## Features

- All four core DIMSE operations
- Azure authentication through `DefaultAzureCredential`, which covers managed identity, service principal and the Azure CLI
- Thread-safe token caching with automatic refresh
- Structured JSON or plain text logs
- HTTP health endpoints for container orchestration
- A configurable registry of C-MOVE destinations
- A multi-stage Docker build that runs as a non-root user
- 401 tests with 95% code coverage

The project is at version 0.1.0, and its package metadata classes it as alpha. Read the [known limits](docs/dicom-behaviour.md#known-limits) before you connect clinical systems.

## Documentation

| Page | Use it to |
|---|---|
| [Azure setup](docs/azure-setup.md) | Create the Azure DICOM service and give the gateway access |
| [Deployment](docs/deployment.md) | Run the gateway in Docker, Kubernetes or Azure Container Instances |
| [Configuration](docs/configuration.md) | Look up a setting, log format or health endpoint |
| [DICOM behaviour](docs/dicom-behaviour.md) | Look up query attributes, status codes, transfer syntaxes and known limits |
| [Architecture](docs/architecture.md) | Learn how the layers fit together |
| [Troubleshooting](docs/troubleshooting.md) | Trace a failed operation to its cause |
| [Contributing](CONTRIBUTING.md) | Set up a development copy and propose a change |
| [Security policy](SECURITY.md) | Report a vulnerability or harden a deployment |
| [Changelog](CHANGELOG.md) | See what each release contains |
| [Code of conduct](CODE_OF_CONDUCT.md) | Read the standards for taking part |

## Quick start

### Prerequisites

- Python 3.11 or later
- An Azure Health Data Services workspace with a DICOM service, as [Azure setup](docs/azure-setup.md) describes
- Azure credentials configured

### Install from source

```bash
git clone https://github.com/enricogasparini/dicom-azure-gateway.git
cd dicom-azure-gateway
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Run locally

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

[Deployment](docs/deployment.md) covers Docker Compose, Kubernetes and Azure Container Instances.

### Verify connectivity

```bash
# C-ECHO: check the gateway is running and can reach Azure
python -m pynetdicom echoscu localhost 11112

# C-STORE: send a DICOM file
python -m pynetdicom storescu localhost 11112 path/to/image.dcm

# C-FIND: query for studies
python -m pynetdicom findscu localhost 11112 \
  -k QueryRetrieveLevel=STUDY \
  -k PatientID \
  -k PatientName \
  -k StudyDate \
  -k StudyInstanceUID
```

A key with no value, such as `PatientID` here, asks for the attribute without filtering on it. The gateway refuses a value with a wildcard, such as `SMITH*`, because Azure cannot match one.

## Configuration

Environment variables hold all the configuration. You must set `DICOM_GATEWAY_DICOMWEB_BASE_URL`, and [Configuration](docs/configuration.md) lists the rest with their defaults. The [.env.example](.env.example) file is a template for all of them except `DICOM_GATEWAY_AZURE_TOKEN_AUDIENCE`.

## C-MOVE destinations

C-MOVE needs a JSON file that maps each destination AE title to a network address. [C-MOVE destinations](docs/configuration.md#c-move-destinations) gives its format.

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

## Licence

The project uses the [MIT licence](LICENSE).
