---
type: reference
audience: Operators and developers checking what a release contains before they install or upgrade
---

# Changelog

This file records every change to this project that is worth noting.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

**If you run 0.1.0, upgrade, then review past moves.** In 0.1.0, a C-MOVE could send more images than the request named. At `INFO` level, the gateway logged each move with its destination and the number of instances. Compare those lines with the moves that you expected, and check each destination for images that it should not hold.

### Changed

- **C-MOVE refuses a request that does not limit itself as DICOM requires**, with `0xA900` and before any search. A move needs a level, and a value in the unique key of that level and of each level above it
- **C-FIND refuses a filter that Azure cannot apply**, with `0xA900`. That includes wildcards, text outside ASCII without a character set and escape sequence that can hold it, and attributes such as `StudyTime` and `PatientSex`. In 0.1.0, the results were too broad, or wrongly empty
- **C-STORE refuses Implicit VR Little Endian** when the sender opens the association, because Azure does not store it. A sender that also offers Explicit VR Little Endian now stores with that. In 0.1.0, the gateway chose implicit VR whenever a sender offered it, and the store failed
- C-STORE accepts images in JPEG Baseline, JPEG Lossless, JPEG 2000 and RLE Lossless, and forwards them without a change. A sender that used to decompress an image for the gateway may now send it compressed. C-MOVE sends it only to a destination that accepts the same syntax, so check your destinations
- The log names each sender whose storage contexts the gateway refuses, with the SOP classes and transfer syntaxes. It also names the syntaxes that a move of more than 12 SOP classes could not offer
- C-FIND and C-MOVE accept a list of UIDs in the unique key of the level, and run one search for each
- A `SERIES` query returns series even without a study UID, and applies `SeriesInstanceUID`
- C-STORE returns `0xA700` for a failure that can pass, such as a timeout, a 429 or a 503, so that a sender can try again. A 401 or 403 counts too, because an administrator can correct the access of the gateway
- On `SIGTERM`, the gateway lets open transfers finish for up to 20 seconds before it stops. The new setting `DICOM_GATEWAY_SHUTDOWN_TIMEOUT` changes the limit
- `DICOM_GATEWAY_MAX_PDU_SIZE` defaults to `65536`, not to unlimited
- The gateway needs pynetdicom 3.0.0, pydicom 3.0.0 and python-json-logger 3.1.0 or later. It could not start with the older python-json-logger versions that 0.1.0 allowed. It does not accept pynetdicom 3.1 or later, because it uses internal parts that a new version can change
- The release workflow runs the tests before it pushes an image, and CI also tests the oldest dependency versions
- C-FIND and C-MOVE cover every match. Searches read pages of 200 results until Azure returns no more, so large queries take longer and return more. If results move because of a deletion during the search, it ends in failure and not in a partial result
- A C-CANCEL during the search for instances now ends a C-MOVE
- **Breaking for custom clients:** `DICOMWebClient.store()` takes the instance as a sequence of buffers, and a second argument, `sop_instance_uid`. The `search_*` methods return iterators, not lists, and `study_uid` is optional in `search_series()`
- C-FIND ends with `0xC000` if a result has another patient ID or UID than the query, which means that the service did not apply the filter. A result that differs only in case still comes back
- The log names the sender of each association that the gateway refuses at the limit of 10 open associations
- **C-STORE refuses an instance whose SOP class differs from the one in the request**, with `0xA900`. The gateway used to forward it. The log names both classes, so check it for senders that this affects
- C-MOVE returns `0xC000`, not `0xC511`, for an instance that it cannot decode, and logs its position

### Removed

- The functions `http_to_dicom_store_status()`, `http_to_dicom_find_status()` and `http_to_dicom_move_status()`, which nothing in the gateway called. The first treated every 409 as success

### Fixed

- Transfers continue when nothing reads the log output. A full pipe used to hold up every operation. The gateway now drops log lines after a wait of one second, and logs how many it dropped when it can write again
- The gateway closes an association when a client or a move destination takes no data for 60 seconds, or stops for 60 seconds part way through a message. Such an association used to stay open without a limit
- C-MOVE no longer gives up on a destination that needs longer than 30 seconds to take one instance. The wait for the answer starts when the destination has the instance
- The gateway no longer aborts an association straight after an operation that takes longer than 60 seconds. The sender can use it again, and the gateway still aborts it after 60 seconds without a message in either direction
- C-MOVE no longer loses the association to the destination when the gateway takes longer than 60 seconds to retrieve one instance. The rest of the move used to fail
- C-FIND and C-MOVE fail when a search answer with status 200 does not hold a list, such as one from a proxy. It used to read as no matches, with success
- C-FIND responses declare their character set and use UTF-8, so names outside Latin-1 no longer arrive as question marks. A name keeps its `Ideographic` and `Phonetic` parts
- C-FIND responses include `QueryRetrieveLevel`
- C-FIND and C-MOVE filter on `PatientBirthDate`, `StudyDescription` and `ManufacturerModelName`
- C-STORE reports success for HTTP 200 or 202 only when the response names the instance as stored. In 0.1.0, any 2xx answer counted, even from a service that is not a DICOM service
- C-STORE no longer copies the instance, and needs about 1.1 times its size in memory instead of 4 times
- C-MOVE can send every storage class that C-STORE accepts. Version 0.1.0 failed to send 64 of them, such as breast projection X-ray, without a line in the log
- C-FIND and C-MOVE accept Chinese text in `ISO 2022 IR 58`
- C-MOVE sends images in Explicit VR Big Endian, and keeps the type of private attributes if the destination accepts explicit VR
- C-MOVE does not forward an instance whose uncompressed pixel data is shorter than its attributes say, or one that Azure returns under another UID
- C-MOVE leaves out a patient whose ID differs from the request only in case, which Azure treats as a match. The log gives the number of instances left out, and the move returns `0xC000` if that is all of them
- The log gives the number of instances for every move that searches, also when it is 0
- The gateway no longer closes its HTTP client while associations are open, which made the rest of each transfer fail
- The gateway notices an expired access token after the host resumes from a pause
- An idle connection to the health port no longer blocks `/healthz` and `/readyz`
- C-STORE reports success for HTTP 409 only when Azure gives failure reason 45070, which means that it already holds the instance. Any other 409 now returns `0xC000`, where 0.1.0 reported success. A 204, or a 2xx that lists a failed instance, returns `0xC000` too
- C-MOVE returns `0xA701`, "Unable to calculate number of matches", when its search for instances fails on any page. If Azure rejects the search as invalid, it returns `0xC000`, because a retry cannot help. In 0.1.0 it reported success and sent nothing
- `/readyz` answers 200 while the DIMSE server is running. In 0.1.0 it always answered 503 under the normal start command
- Searches no longer stop at 100 results without saying so

### Security

- The gateway checks every UID before it uses it in a URL
- The log shows pynetdicom warnings and errors, without any text that could hold patient data
- Failed searches no longer log the search URL, which could hold a patient ID, patient name or accession number. The gateway also turns off request logging in the HTTP library
- Failed retrievals no longer log the retrieval URL, which held the study, series and instance UIDs
- pydicom warnings no longer reach standard error, because they quote malformed query and result values. The gateway turns off the value checks behind them
- For an unexpected error, C-FIND, C-MOVE and C-STORE log its type and location but leave out its text, which could hold patient identifiers
- The 0.1.0 entry below says "no PHI at INFO level". That was wrong, because the gateway logged the full URL of any search that Azure rejected, including the query values. This happened at every level that shows errors, `INFO` among them. Check any logs that you kept from 0.1.0

## [0.1.0] - 2026-04-09

### Added

- DIMSE SCP with C-ECHO, C-STORE, C-FIND, and C-MOVE support via pynetdicom
- DICOMWeb client for Azure Health Data Services (STOW-RS, QIDO-RS, WADO-RS)
- DIMSE-to-DICOMWeb attribute and status code mapping layer
- Azure authentication via `DefaultAzureCredential` (managed identity, service principal, CLI)
- Thread-safe token caching with automatic refresh
- HTTP 409 Conflict handling in STOW-RS (duplicate instances treated as success)
- Configuration via environment variables with `DICOM_GATEWAY_` prefix
- Configurable C-MOVE destination registry via JSON file
- Structured JSON and plain text logging (no PHI at INFO level)
- HTTP health check endpoint (`/healthz`, `/readyz`) for container orchestration
- Docker multi-stage build with non-root user
- Docker Compose for local development
- GitHub Actions CI (lint, type check, test matrix for Python 3.11-3.13)
- GitHub Actions security scanning (pip-audit)
- GitHub Actions Docker build on release tags
- Dependabot for automated dependency updates
- Pre-commit hooks (ruff lint, ruff format, mypy, pytest)
- 95 tests with 90% code coverage
- Documentation for Azure setup, architecture, configuration and deployment
