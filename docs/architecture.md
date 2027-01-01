---
type: explanation
audience: Developers and architects who need to understand the design before they change the gateway or adopt it
---

# Architecture

The gateway separates its work into three layers, so that developers can change and test network handling, translation and Azure access independently.

![A PACS or modality calls the DIMSE SCP layer, which uses the mapping layer and the DICOMWeb client to reach the Azure DICOM service, and sends C-STORE sub-operations to a move destination](assets/gateway-layers.png)

## Layers

### DIMSE SCP layer

The SCP layer in `src/dicom_gateway/scp/` uses [pynetdicom](https://pydicom.github.io/pynetdicom/) to receive DICOM network operations. Each DIMSE service has its own handler module:

| Module | Event | Handler pattern |
|---|---|---|
| `echo.py` | `EVT_C_ECHO` | Returns an integer status |
| `store.py` | `EVT_C_STORE` | Returns an integer status |
| `find.py` | `EVT_C_FIND` | Generator yielding (status, dataset) tuples |
| `move.py` | `EVT_C_MOVE` | Generator yielding the destination, the count, then (status, dataset) tuples |
| `association.py` | `EVT_ACCEPTED` | Logs the storage contexts that the gateway refused |
| `association.py` | `EVT_REJECTED` | Logs an association that the gateway refused at the limit |
| `association.py` | `EVT_DIMSE_SENT`, `EVT_PDU_SENT` | Restarts the pynetdicom idle timer, so that a long operation does not count as silence from the peer |
| `stalled.py` | `EVT_CONN_OPEN` | Closes an association whose peer takes no data or stops part way through a message, and lets a slow move destination take a whole instance before the wait for its answer starts |
| `results.py` | None, shared by `find.py` and `move.py` | Compares each search result with the patient ID and UIDs of the request |
| `errors.py` | None, shared by the handlers | Logs an unexpected error by type and location, without its text |

Each handler receives the pynetdicom event and a DICOMWeb client instance. The server injects the client when it registers the handler, through the 3-tuple handler binding in pynetdicom.

pynetdicom runs each association in its own thread. The handlers and the DICOMWeb client must be thread-safe.

### Mapping layer

The mapping layer in `src/dicom_gateway/mapping/` holds pure functions with no side effects, which makes them easy to test:

| Module | Purpose |
|---|---|
| `query.py` | Finds the query level and maps C-FIND and C-MOVE keys to QIDO-RS filters. Raises `IdentifierError` for a key that Azure cannot filter on |
| `response.py` | Converts QIDO-RS responses back into pydicom `Dataset` objects. The responses are DICOM+JSON, keyed by hexadecimal tags such as `"00100010"` |
| `status.py` | Defines the DICOM status codes that the handlers return |

[Status codes](dicom-behaviour.md#status-codes) lists what each handler returns.

### DICOMWeb client layer

The client layer in `src/dicom_gateway/dicomweb/` makes the HTTP calls:

| Module | Purpose |
|---|---|
| `client.py` | Defines the `DICOMWebClient` Protocol, which uses structural typing |
| `azure_client.py` | Makes the STOW-RS, QIDO-RS and WADO-RS calls to the Azure DICOMWeb v2 API, using the thread-safe `httpx.Client` |
| `auth.py` | Wraps `DefaultAzureCredential` in a thread-safe token provider |
| `errors.py` | Defines the base exception `DICOMWebError` and the exceptions derived from it, `AuthenticationError`, `StowError`, `QidoError` and `WadoError` |

The gateway depends on the Protocol, not on a concrete client. Tests can mock it easily, and another backend could replace Azure in future.

The token provider caches the access token and refreshes it when it is within 5 minutes of expiry. If Azure answers 401, the client does not try again, because the credential and the managed identity service would return the same token. Double-checked locking avoids redundant refreshes under concurrent load.

## Supporting modules

| Module | Purpose |
|---|---|
| `server.py` | Sets up the Application Entity (AE), with its presentation contexts and handlers, and manages the server lifecycle |
| `config.py` | Loads environment variables into an immutable frozen dataclass, and checks the required field in `validate()` |
| `transfer_syntaxes.py` | Lists the [transfer syntaxes](dicom-behaviour.md#transfer-syntaxes) that the gateway accepts from a sender and offers to a destination |
| `logging.py` | Configures JSON logs for aggregation, or plain text for local development. Keeps patient data out of library messages |
| `log_output.py` | Writes the log to standard output, and [drops lines](configuration.md#log-output-that-nothing-reads) instead of waiting when nothing reads it |
| `health.py` | Serves the liveness and readiness endpoints over HTTP on a separate port |
| `__main__.py` | Entry point for `python -m dicom_gateway`. Loads the configuration and starts the health endpoint, if enabled, before the server. On `SIGINT` or `SIGTERM`, lets open associations finish within a [limit](configuration.md#shutdown) |

## DIMSE operations

### C-ECHO

The C-ECHO handler searches Azure for one study, which tells the DIMSE client more than that the gateway process is alive. It returns Success if Azure answers with any status below 500, and Failure otherwise. A 401 or 403 still counts as reachable.

### C-STORE

The C-STORE handler forwards the bytes it receives, which avoids the cost of decoding and encoding them again:

1. It takes a view of the dataset bytes in the buffer that received them, because a copy of a large instance would double the memory it needs.
2. It reads the SOP class at the start of the dataset, and refuses the instance if the request names another class.
3. It builds the start of a DICOM Part 10 file, which is a 128-byte preamble, the DICM prefix and the file meta information.
4. It sends both parts in one POST to the STOW-RS endpoint with `Content-Type: application/dicom`.
5. It checks the response body, because the HTTP status alone does not show what Azure stored.

Azure can answer 409 for several reasons. Only failure reason 45070 proves that it already holds an instance with the same UIDs, so the handler reports success for that reason alone. If the body names a different instance, the store fails.

For a 200 or 202, the body must name the instance in `ReferencedSOPSequence`, the list of stored instances. Without that, the answer could come from a proxy or another service, and the sender could delete images that nobody holds. Azure answers 202 for an instance that it stored with a warning, but still names it as stored, so that store succeeds.

A failure that can pass, such as a timeout, a 503 or missing access to Azure, returns `0xA700`. Many senders try again after that status but treat `0xC000` as final.

### C-FIND

The C-FIND handler turns one query into a QIDO-RS search, which it reads page by page:

1. It reads the query level from `QueryRetrieveLevel`.
2. It maps the attributes with a value to QIDO-RS filters. If Azure cannot apply one, it refuses the query.
3. It runs the search for that level, once for each UID in a list.
4. It compares the patient ID and UIDs of each result with the query, and ends the query if they differ in more than case.
5. It converts each DICOM+JSON result into a pydicom `Dataset`.
6. It returns the attributes that the original identifier asked for, with the query level and the character set.
7. It checks for cancellation through `event.is_cancelled` before each result.

The client in `azure_client.py` asks for 200 results at a time, the most that Azure allows, and stops when no new results remain. It fetches a page only when the handler needs it, so a cancelled query sends no more searches.

Azure returns the newest match first, so an arrival moves the other results down and a deletion moves them up. Each page starts at the last result of the page before, which lets the client tell the two apart:

- If a page includes a result that the client has seen, nothing is missing. The client drops the repeat and continues.
- If it includes none, a deletion may have moved a match past the point already read. The client raises an error, so that a partial result never looks complete.

### C-MOVE

C-MOVE is the most complex operation, because each instance needs its own sub-operation:

1. The handler looks up the destination AE title in the configured registry.
2. It checks that the keys limit the move, and refuses it if they do not.
3. It finds the matching instances through QIDO-RS, reading every page and checking for cancellation after each result. It leaves out, counts and logs any whose identifiers differ from the request in case.
4. It passes the address, port, SOP classes and instance count to pynetdicom, which opens an association to the destination for those classes in each supported transfer syntax.
5. It retrieves each instance through WADO-RS and decodes it into a pydicom `Dataset`. It checks the instance UID and the length of uncompressed pixel data.
6. It passes each dataset to pynetdicom, which sends it to the destination by C-STORE. It logs any answer other than success.
7. It checks for cancellation again before each instance.

The [status codes](dicom-behaviour.md#status-codes) tell a failed search from a refused move. pynetdicom reports success for a count of 0 without reading a status, so the handler first gives it a placeholder count of 1.

## Technology choices

| Choice | Rationale |
|---|---|
| `httpx` over `requests` | Thread-safe client, built-in retry through its transport, modern API |
| `src/` package layout | PyPA recommends it, and it prevents import path issues |
| Frozen dataclass configuration | No dependencies, immutable after creation, simple to test |
| `hatchling` build backend | Modern, and handles the `src/` layout natively |
| Python Protocol for the client | Duck typing, easy to mock, no inheritance needed |
| Python 3.11 or later | Modern typing syntax (`str \| None`), and `tomllib` in the standard library |
