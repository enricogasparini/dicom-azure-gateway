---
type: reference
audience: Integration engineers checking whether the gateway suits a PACS or modality, and how it will answer
---

# DICOM behaviour reference

This reference lists what the gateway accepts, how it translates it and what it returns. The facts about the Azure service come from Microsoft's [DICOM Conformance Statement v2](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicom-services-conformance-statement-v2).

The [glossary](#glossary) explains the terms.

## Known limits

These limits follow from the current code:

| Limit | Effect |
|---|---|
| Azure compares only the UIDs of an instance that it already holds, not its content. | A sender can correct an image and send it again under the same UIDs. Azure keeps the old image and drops the corrected one, but the sender sees success. Delete the old instance from Azure first. |
| Azure gives search results in pages, and the data can change between two pages. | If a deletion moves the results, C-FIND ends with `0xC000` and C-MOVE with `0xA701`. Run it again. |
| The gateway cannot detect every change during a search. | The results can leave out a match that arrives after the search starts, or one that Azure moves to an earlier page. They can include one that Azure has since deleted. |
| A shutdown waits 20 seconds for open associations, then ends them. | The sender of a longer transfer sees an abort and must send the rest again. [Shutdown](configuration.md#shutdown) explains the setting. |
| C-MOVE finds every matching instance before it sends the first. | A large move starts slowly. pynetdicom refuses a move of more than 65,535 instances with `0xC516`. |
| pynetdicom connects to the destination before the gateway can report why it refuses a C-MOVE. | If the destination is down, the client receives `0xA801` whatever the real cause. The log gives that cause. |
| C-STORE checks the response against the SOP instance UID in the command, not the one in the dataset. | If a sender gives two different UIDs, it receives `0xC000` although Azure holds the instance under the UID in the dataset. |
| One association can offer at most 128 presentation contexts. | If a move finds instances of more than 128 SOP classes, those of the other classes fail. The log says so, and the response counts them. |
| Azure accepts only transfer syntaxes with explicit value representations. | The gateway accepts Implicit VR Little Endian from a sender and forwards it without converting it, so Azure does not accept it. The sender sees an error. |
| One failed retrieval ends the whole move. | The gateway does not send the instances that remain, and the response counts them as failed. |
| The gateway accepts no compressed transfer syntaxes. | It rejects a sender that offers only a compressed syntax such as JPEG 2000. C-MOVE cannot forward an instance that Azure holds compressed. |
| Azure cannot filter on every attribute. | C-FIND and C-MOVE refuse a filter outside the [query attributes](#query-attributes), such as `StudyTime` or `PatientSex`, with `0xA900`. |
| Azure ignores case when it matches, and ignores accents in names. | C-FIND can return a patient whose ID differs only in case. C-MOVE leaves out such a patient and logs the number of instances. If nothing is left to send, it fails. |
| The gateway asks for no extra fields, so Azure returns only its default attributes and those used as filters. | An attribute such as `StudyTime` or `PatientSex` comes back empty even when Azure holds a value. |
| Azure cannot match wildcards. | The gateway refuses a value that contains `*` or `?` with `0xA900`. The exception is `*` alone, which means no filter, but not in a UID or in a key that a move needs. |
| A `PATIENT` query searches instances. | It returns one result for each instance, so the same patient can appear many times. |

## Presentation contexts

| Role | SOP classes |
|---|---|
| Supported (SCP) | Verification |
| Supported (SCP) | All storage SOP classes, from `AllStoragePresentationContexts` in pynetdicom |
| Supported (SCP) | Patient Root and Study Root Query/Retrieve, Find and Move |
| Requested (SCU) | The storage SOP classes of the instances that a C-MOVE finds, for its C-STORE sub-operations |

A move can include every storage class that the gateway accepts, up to the limit of 128 for each association. If Azure does not give the class of an instance, the gateway fills the list with the common storage classes in `StoragePresentationContexts`.

## Transfer syntaxes

The gateway sets no transfer syntaxes of its own, so every context uses the pynetdicom defaults:

| Transfer syntax | UID |
|---|---|
| Implicit VR Little Endian | `1.2.840.10008.1.2` |
| Explicit VR Little Endian | `1.2.840.10008.1.2.1` |
| Deflated Explicit VR Little Endian | `1.2.840.10008.1.2.1.99` |
| Explicit VR Big Endian | `1.2.840.10008.1.2.2` |

## Association settings

| Setting | Value | Source |
|---|---|---|
| Concurrent associations | 10 | pynetdicom default |
| ACSE timeout | 30 seconds | pynetdicom default |
| DIMSE timeout | 30 seconds | pynetdicom default |
| Network timeout | 60 seconds | pynetdicom default |
| Calling AE title check | None | pynetdicom default |
| Called AE title check | None | pynetdicom default |

No environment variable changes these values.

## Query levels

| `QueryRetrieveLevel` | Search that C-FIND runs |
|---|---|
| `STUDY`, or no level | `/studies` |
| `SERIES` | `/series` |
| `IMAGE` or `PATIENT` | `/instances` |
| Any other level | None. The gateway refuses the query with `0xA900` |

The UIDs in a query go to Azure as filters. Azure accepts patient and study filters only in this form, and a Patient Root query below `PATIENT` level always has a patient ID.

### Scope of a move

C-MOVE searches `/instances`, but only after it checks the keys. DICOM PS3.4 section C.4.2 requires a value in the unique key of the level and of each level above it:

| `QueryRetrieveLevel` | Keys that Study Root needs | Keys that Patient Root needs |
|---|---|---|
| `PATIENT` | Not a level of this model | `PatientID` |
| `STUDY` | `StudyInstanceUID` | `PatientID` and `StudyInstanceUID` |
| `SERIES` | `StudyInstanceUID` and `SeriesInstanceUID` | The same, and `PatientID` |
| `IMAGE` | `StudyInstanceUID`, `SeriesInstanceUID` and `SOPInstanceUID` | The same, and `PatientID` |

The gateway refuses a move with `0xA900`, before any search, in these cases:

- The level is missing or unknown.
- A key that the level needs is missing or empty.
- A key has a wildcard, or a value that is not a valid UID.
- A unique key below the level has a value.
- Any other key has a value that Azure cannot filter on.

The gateway also compares each search result with the unique keys. If one differs only in case, the move leaves it out. If one differs in any other way, the move ends with `0xA701` and sends nothing.

### Lists of UIDs

C-FIND and C-MOVE accept a list of UIDs in the unique key of the level, such as two or more studies at `STUDY` level. The gateway runs one search for each UID. It refuses a list in a key above the level with `0xA900`, because DICOM allows only one value there.

## Query attributes

The gateway sends an attribute to Azure as a filter when it has a value, if Azure documents it as searchable at that level:

| Attributes | Levels |
|---|---|
| `StudyInstanceUID`, `PatientID`, `PatientName`, `PatientBirthDate`, `AccessionNumber`, `ReferringPhysicianName`, `StudyDate`, `StudyDescription`, `ModalitiesInStudy` | All |
| `SeriesInstanceUID`, `Modality`, `PerformedProcedureStepStartDate`, `ManufacturerModelName` | `SERIES`, `IMAGE` and `PATIENT` |
| `SOPInstanceUID` | `IMAGE` and `PATIENT` |

`StudyDate` and `PatientBirthDate` can be a range. Every other value must match exactly.

The gateway refuses a query that has a value in any other attribute. DICOM also lets a server ignore such a filter and mark each match with the status `0xFF01`. Many clients show those matches as they show any other, so a user could read results for the wrong patients as an answer. A refused query cannot mislead anyone, and the log names the attribute.

## C-FIND responses

Each match holds the attributes that the client asked for, and these two:

| Attribute | Value |
|---|---|
| `QueryRetrieveLevel` | The level of the query, or `STUDY` if the query gave none |
| `SpecificCharacterSet` | `ISO_IR 192` (UTF-8), whichever character set the query used |

UTF-8 can carry every character that Azure returns. A name keeps its `Alphabetic`, `Ideographic` and `Phonetic` parts. If a value is not valid Unicode, the query fails with `0xC000`.

The gateway reads the query in the character set that it declares. It refuses a filter with characters outside ASCII if the query declares no character set, an unknown one or only the default `ISO_IR 6`, because it could search for the wrong text.

## Status codes

| Operation | Outcome | DICOM status |
|---|---|---|
| C-ECHO | Azure answers with an HTTP status below 500 | `0x0000` Success |
| C-ECHO | Azure is unreachable, answers 500 or above, or no token is available | `0xC000` Failure |
| C-STORE | HTTP 200 or 202, when the response names this instance in `ReferencedSOPSequence` and lists no failed instance | `0x0000` Success. The log gives the reason for any warning |
| C-STORE | HTTP 409 with failure reason 45070, which means that Azure already holds an instance with the same UIDs | `0x0000` Success |
| C-STORE | HTTP 204, or HTTP 200 or 202 with a failed instance or without this instance in the response | `0xC000` Failure |
| C-STORE | HTTP 401, 403, 408, 424, 429 or 500 and above, no answer from Azure, or no access token | `0xA700` Out of resources, so that the sender keeps the instance and can try again |
| C-STORE | HTTP 409 with any other reason, for another instance, or with a body that the gateway cannot read | `0xC000` Failure |
| C-STORE | Empty dataset, any other HTTP status or any error | `0xC000` Failure |
| C-FIND | Each match | `0xFF00` Pending |
| C-FIND | The search ends, with or without matches | `0x0000` Success |
| C-FIND | The client cancels | `0xFE00` Cancel |
| C-FIND | The gateway cannot apply the [level or a filter](#query-attributes) | `0xA900` Identifier does not match SOP class |
| C-FIND | The search fails, on the first page or a later one | `0xC000` Failure, after any matches already sent |
| C-MOVE | The registry does not hold the destination, or the destination refuses the association | `0xA801` Move destination unknown |
| C-MOVE | The [scope of the move](#scope-of-a-move) is missing or not safe | `0xA900` Identifier does not match SOP class. The gateway searches for nothing, and the response counts one failed sub-operation as a placeholder |
| C-MOVE | The search finds no instances | `0x0000` Success, with no sub-operations |
| C-MOVE | The search finds instances, but the identifiers of all of them differ from the request in case | `0xC000` Failure. The response counts one failed sub-operation as a placeholder |
| C-MOVE | Azure rejects the search with an HTTP status that a retry cannot change, such as 400 | `0xC000` Failure, with the same placeholder |
| C-MOVE | The search for instances fails in any other way, on the first page or a later one | `0xA701` Unable to calculate number of matches. The gateway sends nothing, and the response counts one failed sub-operation as a placeholder |
| C-MOVE | The destination accepts every instance | `0x0000` Success |
| C-MOVE | The destination accepts only some instances | `0xB000` Warning |
| C-MOVE | The destination accepts none | `0xA702` Failure |
| C-MOVE | An instance fails to retrieve, the gateway cannot decode it, or its uncompressed pixel data is shorter than its attributes say | `0xC000` Failure, and the move stops there |
| C-MOVE | The client cancels | `0xFE00` Cancel |

## Glossary

| Term | Meaning |
|---|---|
| ACSE | Association Control Service Element, the part of DICOM that opens and closes associations |
| AE | Application Entity, a DICOM system on the network. Its AE title is its name |
| AKS | Azure Kubernetes Service |
| Association | The connection that two DICOM systems negotiate before they exchange messages |
| C-ECHO | The DIMSE operation that tests a connection |
| C-FIND | The DIMSE operation that searches for studies, series or instances |
| C-MOVE | The DIMSE operation that asks a system to send instances to a destination |
| C-STORE | The DIMSE operation that sends one instance |
| CI | Continuous integration, the checks that GitHub Actions runs on each change |
| DICOM | Digital Imaging and Communications in Medicine, the standard for medical images and the messages that move them |
| DICOMWeb | The DICOM operations as a REST API over HTTP |
| DIMSE | DICOM Message Service Element, the original DICOM network protocol |
| Instance | One DICOM object, such as a single image |
| Modality | Equipment that produces images, such as a CT scanner |
| PACS | Picture Archiving and Communication System, which stores medical images |
| PDU | Protocol Data Unit, one packet of a DICOM association |
| PHI | Protected health information |
| Presentation context | One SOP class, with the transfer syntaxes offered for it in an association |
| QIDO-RS | The DICOMWeb search service |
| RBAC | Role-based access control |
| Root | The query model that a client uses. Patient Root starts at the patient, and Study Root at the study |
| SCP, SCU | Service Class Provider and Service Class User, the sides that answer and make a DICOM request |
| SOP class | Service-Object Pair class, the kind of object and what a system can do with it, such as storing CT images |
| STOW-RS | The DICOMWeb store service |
| Sub-operation | One C-STORE that a C-MOVE makes, for a single instance |
| TLS | Transport Layer Security, which encrypts network traffic |
| Transfer syntax | The encoding of a dataset, including any compression |
| UID | Unique identifier for a study, series, instance or SOP class |
| Unique key | The attribute that identifies one patient, study, series or instance |
| VR | Value representation, the data type of a DICOM attribute. Explicit syntaxes state it in the data |
| WADO-RS | The DICOMWeb retrieve service |
