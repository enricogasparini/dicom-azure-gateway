# Architecture

The gateway is structured as three distinct layers with clear separation of concerns.

## Overview

```
DIMSE SCU (PACS / Modality)
        |
        v
+---------------------------+
|     DIMSE SCP Layer       |  src/dicom_gateway/scp/
|  (C-ECHO/STORE/FIND/MOVE)|
+---------------------------+
|     Mapping Layer         |  src/dicom_gateway/mapping/
|                           |
+---------------------------+
|     DICOMWeb Client       |  src/dicom_gateway/dicomweb/
|  (STOW/QIDO/WADO-RS)     |
+---------------------------+
        |
        v
Azure Health Data Services DICOM (DICOMWeb v2)
```

## Layers

### 1. DIMSE SCP Layer (`src/dicom_gateway/scp/`)

The SCP layer uses [pynetdicom](https://pydicom.github.io/pynetdicom/) to receive DICOM network operations. Each DIMSE service has its own handler module:

| Module | Event | Handler Pattern |
|---|---|---|
| `echo.py` | `EVT_C_ECHO` | Returns int status |
| `store.py` | `EVT_C_STORE` | Returns int status |
| `find.py` | `EVT_C_FIND` | Generator yielding (status, dataset) tuples |
| `move.py` | `EVT_C_MOVE` | Generator yielding destination, count, then (status, dataset) tuples |

Each handler receives the pynetdicom event and a DICOMWeb client instance (injected at registration time via pynetdicom's 3-tuple handler binding).

**Threading model:** pynetdicom runs each association in its own thread. The handlers and the DICOMWeb client must be thread-safe.

### 2. Mapping Layer (`src/dicom_gateway/mapping/`)

Pure functions with no side effects, making them trivially testable:

- **`query.py`** -- Maps DICOM C-FIND identifier attributes to QIDO-RS query parameters. Determines the query level (STUDY, SERIES, IMAGE) and extracts searchable attributes.

- **`response.py`** -- Converts QIDO-RS JSON responses (DICOM+JSON format with tag hex keys like `"00100010"`) back into pydicom `Dataset` objects for C-FIND response identifiers. Only returns attributes that were requested in the original query.

- **`status.py`** -- Maps HTTP status codes to DICOM status codes. For example, HTTP 200 maps to DICOM Success (0x0000), HTTP 409 Conflict is treated as success for STOW-RS (instance already exists), and HTTP 503 maps to Out of Resources (0xA700).

### 3. DICOMWeb Client Layer (`src/dicom_gateway/dicomweb/`)

- **`client.py`** -- Defines the `DICOMWebClient` Protocol (structural typing). The gateway depends on this interface, not a concrete implementation. This allows easy mocking in tests and potential future backends.

- **`azure_client.py`** -- The Azure Health Data Services implementation using `httpx.Client` (thread-safe). Implements STOW-RS, QIDO-RS, and WADO-RS against the Azure DICOMWeb v2 API.

- **`auth.py`** -- Thread-safe token provider wrapping `DefaultAzureCredential`. Caches the access token and refreshes it when within 5 minutes of expiry. Uses a double-checked locking pattern to avoid redundant token refreshes under concurrent load.

- **`errors.py`** -- Exception hierarchy: `DICOMWebError` (base), `AuthenticationError`, `StowError`, `QidoError`, `WadoError`.

## Supporting Modules

- **`server.py`** -- Orchestrates the Application Entity (AE) setup, presentation context registration, handler wiring, and server lifecycle.

- **`config.py`** -- Immutable frozen dataclass loaded from environment variables. Includes a `validate()` method for required field checks.

- **`logging.py`** -- Configures structured logging with JSON (for log aggregation) or plain text (for local development) formatters.

- **`health.py`** -- Lightweight HTTP server on a separate port exposing `/healthz` (liveness) and `/readyz` (readiness, checks if the SCP server is running) endpoints.

- **`__main__.py`** -- Entry point for `python -m dicom_gateway`. Handles configuration loading, signal-based graceful shutdown, and optionally starts the health endpoint.

## DIMSE Operation Details

### C-ECHO

The simplest operation. The handler pings the DICOMWeb endpoint to verify backend connectivity. Returns DICOM Success if the endpoint is reachable, Failure otherwise. This gives DIMSE clients a meaningful verification rather than just confirming the gateway process is alive.

### C-STORE

1. Receives raw DICOM bytes from the association (avoids decode/re-encode overhead)
2. Builds a DICOM Part 10 bytestream (128-byte preamble + DICM prefix + file meta + dataset)
3. POSTs to the STOW-RS endpoint with `Content-Type: application/dicom`
4. HTTP 409 Conflict (instance already exists) is treated as success

### C-FIND

1. Determines the query level from `QueryRetrieveLevel` (STUDY, SERIES, or IMAGE)
2. Extracts searchable DICOM attributes and maps them to QIDO-RS query parameters
3. Executes the appropriate QIDO-RS search (scoped by study/series UID where applicable)
4. Converts each DICOM+JSON result back to a pydicom Dataset
5. Yields only the attributes that were requested in the original identifier
6. Supports cancellation via `event.is_cancelled`

### C-MOVE

The most complex operation, involving multiple sub-operations:

1. Looks up the move destination AE title in the configured destinations registry
2. Yields the destination address and port to pynetdicom
3. Discovers matching instances via QIDO-RS
4. For each instance:
   - Retrieves the DICOM bytes via WADO-RS
   - Decodes into a pydicom Dataset
   - Yields to pynetdicom, which opens a sub-association to C-STORE the instance to the destination
5. Supports cancellation between instances

## Presentation Contexts

The AE is configured with:

- **Supported contexts (SCP role):** Verification, all storage SOP classes (`AllStoragePresentationContexts`), Patient Root and Study Root Q/R Find and Move
- **Requested contexts (SCU role):** Storage SOP classes (`StoragePresentationContexts`, limited to 128 per the DICOM association negotiation maximum). These are needed for C-MOVE sub-operations where the gateway acts as a C-STORE SCU to forward instances to the destination.

## Technology Choices

| Choice | Rationale |
|---|---|
| `httpx` over `requests` | Thread-safe client, built-in retry via transport, modern API |
| `src/` package layout | PyPA recommended, prevents import path issues |
| Frozen dataclass config | No dependencies, immutable after creation, simple to test |
| `hatchling` build backend | Modern, handles src/ layout natively |
| Python Protocol for client | Duck typing, easy to mock, no inheritance needed |
| Python >= 3.11 | Modern typing syntax (`str \| None`), `tomllib` in stdlib |
