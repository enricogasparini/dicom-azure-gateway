---
type: how-to
audience: Operators and engineers with a gateway that does not start or an operation that fails, who need to find the cause
---

# Troubleshoot the gateway

Start with the logs, because most DICOM failures reach the client only as a status code. Set `DICOM_GATEWAY_LOG_FORMAT=text` for logs that are easier to read by eye.

## The gateway does not start

| Symptom | Cause | Fix |
|---|---|---|
| `Configuration error: DICOM_GATEWAY_DICOMWEB_BASE_URL is required` | The gateway has no Azure service URL | Set the variable, as [Azure setup](azure-setup.md#3-create-a-dicom-service) describes |
| `ValueError` naming an invalid number | A port, timeout, retry or PDU setting is not a number | Correct the setting in [Configuration](configuration.md#gateway-settings) |
| Compose reports that `DICOM_GATEWAY_DICOMWEB_BASE_URL` is missing a value | Compose did not find the `.env` file in the repository root | Pass `--env-file .env`, as [Deployment](deployment.md#run-with-docker-compose) shows |
| Kubernetes never marks the pod as ready | The readiness probe uses `/readyz` with version 0.1.0, where it always answers 503 | Follow [Health endpoint](configuration.md#health-endpoint) |

## C-ECHO fails

1. With `DICOM_GATEWAY_LOG_LEVEL` at `INFO` or lower, look for a `C-ECHO from` line in the logs. If there is none, the request did not reach the gateway, so check the host, port, firewall and that the gateway is running.
2. If the line says `backend unreachable`, look for `DICOMWeb ping failed` before it, with the error that caused it.
3. If the error is `Failed to obtain Azure access token`, check the credentials in [Azure authentication](configuration.md#azure-authentication).
4. If it is a connection error, check that the host can reach the Azure service URL over HTTPS.
5. If there is no `DICOMWeb ping failed` line, Azure answered with an HTTP status of 500 or above.

A successful C-ECHO does not prove that the role assignment works. Run a C-FIND to check that.

## C-STORE fails or images are missing

1. Find the instance in the logs by its SOP instance UID.
2. If the line reads `STOW-RS completed` with `HTTP 409`, Azure already held an instance with the same UIDs, and kept that one. To replace it, delete it from Azure and send the new one.
3. If it shows `HTTP 202`, Azure stored the instance with a warning. Searches may not find it by the attributes that failed validation.
4. If the line reads `STOW-RS failed` with status 401 or 403, check the identity of the gateway and assign it the **DICOM Data Owner** role. The sender received `0xA700`, so it may still hold the instance.
5. If it reads `STOW-RS failed: 409`, Azure did not store the instance. Look up the failure reason in the [conformance statement](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicom-services-conformance-statement-v2).
6. If it says that the response does not name the instance as stored, something other than the DICOM service may have answered. Check `DICOM_GATEWAY_DICOMWEB_BASE_URL` and any proxy.
7. If the sender received `0xA700`, the cause can pass, such as a timeout, a busy service or missing access. Correct the access if that is the cause, then send the instance again.
8. If the sender received `0xA900`, look for `the request gives SOP class`. The sender labels the instance with another class than its dataset has, so correct the sender.
9. If no line names the instance, look for `Refused storage contexts from` with the AE title of the sender. Compare the syntaxes in that line with the supported [transfer syntaxes](dicom-behaviour.md#transfer-syntaxes). Set the sender to offer one of those. Many devices have a setting for Explicit VR Little Endian.

Version 0.1.0 logged every 409 as `STOW-RS completed`, whatever the reason. Search for the instance on Azure before you treat a 409 from that version as stored.

## C-FIND returns too much, too little or an error

| Symptom | Likely cause |
|---|---|
| Exactly 100 results | Version 0.1.0, which reads only the first page of results |
| Status `0xC000` after some matches, with `search incomplete` in the log | The results changed during the search. Run the query again |
| Empty attributes | Azure did not return them |
| Status `0xA900`, with `Refused a C-FIND` in the log | Azure cannot apply a filter in the query. The log names the attribute and the reason, such as a wildcard |
| Results that ignore a filter | Version 0.1.0, which leaves out a filter that it does not map |
| Status `0xC000`, with `QIDO-RS failed: 400` in the log | Azure cannot search on one of the attributes sent |
| Status `0xC000`, with `the response is not a list` in the log | Something other than the DICOM service may have answered. Check `DICOM_GATEWAY_DICOMWEB_BASE_URL` and any proxy |
| Status `0xC000`, with `returned a result with another` in the log | The service did not apply the patient ID or a UID in the query. Check that `DICOM_GATEWAY_DICOMWEB_BASE_URL` names the Azure service |
| `QIDO-RS failed: 403` in the log | The identity has no DICOM role |

[DICOM behaviour](dicom-behaviour.md) lists the attributes, searches and limits behind each of these.

## C-MOVE sends nothing

1. If the client receives `0xA801`, compare the destination AE title with the keys in the [destinations file](configuration.md#c-move-destinations). The match is case-sensitive. The same status appears when the destination refuses the association, so check that the gateway can open a TCP connection to it.
2. If the destinations file is missing, the gateway starts without an error and knows no destinations. Check the path, and check that the container mounts the file.
3. If the client receives `0xA701`, the search for instances failed. Look for `QIDO-RS discovery for C-MOVE failed` in the logs, which give the cause.
4. If the client receives `0xA900`, the gateway refused the move because its keys do not limit it safely. Look for `Refused a C-MOVE`, and compare the request with [Scope of a move](dicom-behaviour.md#scope-of-a-move).
5. If the move reports success with no images, the search found no match. Version 0.1.0 also reported success when the search failed, so check its logs for the line in step 3.
6. If the move stops with `0xC000`, look for `C-MOVE left out`. It means that the patient ID or a UID differs from the one in Azure in upper and lower case. Copy the value from Azure and run the move again.
7. If that line is not there, look for `QIDO-RS failed: 400`, which means that Azure rejected the search, or for `Failed to retrieve instance for C-MOVE`. The second gives the position of the instance, such as `(3 of 10)`. One failed instance ends the move.
8. If the log has `because it took no data`, the destination stopped reading, and the rest of the move failed. Check the destination, then run the move again.
9. If only some instances arrive, look for `C-MOVE left out`, as in step 6. Then look for `The C-MOVE destination answered` and for lines from `pynetdicom`, which give the reason for each instance that the destination did not accept. `No presentation context` with the name of a syntax means that the destination does not accept it, or that the gateway did not offer it. In the second case, the log also has a line with `did not offer`. Move fewer studies or series at a time, so that each move holds 12 SOP classes or fewer.
