---
type: how-to
audience: Platform engineers who run the gateway in Docker, Kubernetes or Azure Container Instances, and then monitor it
---

# Deploy the gateway

Choose Docker, Kubernetes or Azure Container Instances below. Complete [Azure setup](azure-setup.md) first, so that you have a service URL and credentials.

## Docker

### Build the image

```bash
docker build -f docker/Dockerfile -t dicom-gateway:latest .
```

The Dockerfile has two stages:

| Stage | What it does |
|---|---|
| Builder | Installs the gateway and its dependencies into a clean prefix |
| Runtime | Copies only the installed packages into a `python:3.12-slim` base image, and creates the non-root `dicom` user |

The resulting image is small, because it leaves out the build tools, the source checkout and the development dependencies.

When a maintainer pushes a tag that starts with `v`, the `docker.yml` workflow runs the tests, then builds the same image and pushes it to `ghcr.io/enricogasparini/dicom-azure-gateway`. The Kubernetes and Container Instances examples use that image. If the project has no release yet, build the image yourself and push it to your own registry.

### Run with Docker

```bash
docker run -d \
  --name dicom-gateway \
  --stop-timeout 30 \
  -p 11112:11112 \
  -p 8080:8080 \
  -e DICOM_GATEWAY_DICOMWEB_BASE_URL=https://workspace-service.dicom.azurehealthcareapis.com \
  -e AZURE_TENANT_ID=your-tenant-id \
  -e AZURE_CLIENT_ID=your-client-id \
  -e AZURE_CLIENT_SECRET=your-client-secret \
  dicom-gateway:latest
```

### Run with Docker Compose

Run these commands from the repository root:

```bash
cp .env.example .env
# Edit .env with your Azure DICOM service URL and credentials
docker compose --env-file .env -f docker/docker-compose.yml up -d
```

Compose needs `--env-file .env` because it otherwise looks for `.env` beside the Compose file, in `docker/`.

The Compose file sets the AE title, log level, log format and destinations path itself, and those values override `.env`. Edit `docker/docker-compose.yml` to change them. It also mounts `docker/move_destinations.json`, which holds only an example destination, so replace that before you use C-MOVE.

### C-MOVE destinations in Docker

Mount the [destinations file](configuration.md#c-move-destinations) read-only, and point the gateway at it:

```bash
docker run -d \
  --name dicom-gateway \
  --stop-timeout 30 \
  -p 11112:11112 \
  -p 8080:8080 \
  -v /path/to/move_destinations.json:/etc/dicom-gateway/move_destinations.json:ro \
  -e DICOM_GATEWAY_MOVE_DESTINATIONS_FILE=/etc/dicom-gateway/move_destinations.json \
  -e DICOM_GATEWAY_DICOMWEB_BASE_URL=https://workspace-service.dicom.azurehealthcareapis.com \
  -e AZURE_TENANT_ID=your-tenant-id \
  -e AZURE_CLIENT_ID=your-client-id \
  -e AZURE_CLIENT_SECRET=your-client-secret \
  dicom-gateway:latest
```

### Networking

The gateway listens on two ports:

| Port | Protocol | Purpose |
|---|---|---|
| 11112 | TCP (DIMSE) | DICOM association listener |
| 8080 | HTTP | Health check endpoint |

The gateway makes **outbound** HTTPS connections to Azure. For C-MOVE, it also makes outbound TCP connections to the move destination addresses. Make sure that firewall rules allow both.

If the move destination is on the Docker host network, use `--add-host=host.docker.internal:host-gateway` or `--network=host`.

## Kubernetes

### Deployment manifest

The readiness probe checks the DIMSE port, which works with every version. After 0.1.0 you can use [`/readyz`](configuration.md#health-endpoint) instead:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: dicom-gateway
spec:
  replicas: 1
  selector:
    matchLabels:
      app: dicom-gateway
  template:
    metadata:
      labels:
        app: dicom-gateway
    spec:
      terminationGracePeriodSeconds: 30  # a shutdown takes up to 26 seconds
      containers:
        - name: dicom-gateway
          image: ghcr.io/enricogasparini/dicom-azure-gateway:latest
          ports:
            - containerPort: 11112
              name: dimse
            - containerPort: 8080
              name: health
          env:
            - name: DICOM_GATEWAY_DICOMWEB_BASE_URL
              value: "https://workspace-service.dicom.azurehealthcareapis.com"
            - name: DICOM_GATEWAY_LOG_FORMAT
              value: "json"
          livenessProbe:
            httpGet:
              path: /healthz
              port: health
            initialDelaySeconds: 5
            periodSeconds: 10
          readinessProbe:
            tcpSocket:
              port: dimse
            initialDelaySeconds: 5
            periodSeconds: 10
          resources:
            requests:
              memory: "128Mi"
              cpu: "100m"
            limits:
              memory: "2Gi"  # see Memory below
              cpu: "500m"
```

### Service

```yaml
apiVersion: v1
kind: Service
metadata:
  name: dicom-gateway
spec:
  type: LoadBalancer
  ports:
    - port: 11112
      targetPort: dimse
      name: dimse
  selector:
    app: dicom-gateway
```

### Authentication with managed identity

On AKS, use workload identity or pod-managed identity so that the gateway needs no secrets:

1. Enable workload identity on your AKS cluster.
2. Create a user-assigned managed identity.
3. Give that identity the **DICOM Data Owner** role, as [Azure setup](azure-setup.md#use-managed-identity-azure-hosted-production) shows.
4. Federate the identity with the Kubernetes service account.

You do not need to set any `AZURE_*` environment variables.

### C-MOVE destinations in a ConfigMap

Hold the destinations in a ConfigMap:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: dicom-move-destinations
data:
  move_destinations.json: |
    {
      "PACS_DEST": {"host": "192.168.1.100", "port": 11112},
      "WORKSTATION": {"host": "10.0.0.50", "port": 104}
    }
```

Mount it in the Deployment:

```yaml
volumes:
  - name: move-destinations
    configMap:
      name: dicom-move-destinations
containers:
  - name: dicom-gateway
    volumeMounts:
      - name: move-destinations
        mountPath: /etc/dicom-gateway
    env:
      - name: DICOM_GATEWAY_MOVE_DESTINATIONS_FILE
        value: /etc/dicom-gateway/move_destinations.json
```

## Azure Container Instances

Use Azure Container Instances for a quick deployment without Kubernetes:

```bash
az container create \
  --name dicom-gateway \
  --resource-group rg-dicom-gateway \
  --image ghcr.io/enricogasparini/dicom-azure-gateway:latest \
  --ports 11112 8080 \
  --environment-variables \
    DICOM_GATEWAY_DICOMWEB_BASE_URL=https://workspace-service.dicom.azurehealthcareapis.com \
  --assign-identity \
  --restart-policy Always
```

The new container cannot reach any DICOM data until you assign its managed identity [a DICOM role](azure-setup.md#4-configure-authentication).

## Production

### Scaling

The gateway runs one threaded association server. pynetdicom handles each association in its own thread, so several modalities can connect at once, up to its default limit of 10 associations. The log names the sender of each association refused at that limit. For high throughput, consider running several gateway replicas behind a TCP load balancer.

### Memory

The gateway holds each instance in memory while it forwards it, so size the limit for the largest instance and the number of transfers at once. An idle gateway needs about 100 MiB. Add these amounts for each transfer in progress:

| Operation | Memory for each instance |
|---|---|
| C-STORE | 1.1 times its size, or 4 times if `DICOM_GATEWAY_MAX_PDU_SIZE` is `0` |
| C-MOVE | 4 times its size, or up to 7 times if the destination sets no limit on PDU size |

The limit of 2 GiB in the manifest allows ten C-STORE transfers of 170 MiB, or one C-MOVE of an instance of 275 MiB. Raise it for larger objects, such as breast tomosynthesis or enhanced multi-frame CT. If the gateway exceeds the limit, Kubernetes ends it and every open transfer fails.

These figures come from tests with instances of 64 and 128 MiB. Test with your own largest instance before you go live. Azure accepts up to 4 GB in one request.

### Logging

Use `DICOM_GATEWAY_LOG_FORMAT=json` in production, so that a log service can parse the entries. [Logs and patient data](configuration.md#logs-and-patient-data) explains what each level writes.

### Monitoring

`/healthz` gives basic health monitoring. For more detail, collect the JSON logs and watch for:

- Entries with `operation: C-STORE` at error level, which are STOW-RS failures
- Entries with `operation: C-STORE` and a `stow_status` of 409, which are instances that Azure already held under the same UIDs. A corrected image sent again [is not stored](dicom-behaviour.md#known-limits)
- Entries with `operation: C-FIND` or `operation: C-MOVE` that start with `Refused`, which are requests that the gateway could not apply safely
- Entries with `dropped_lines`, which mean that the log [has a gap](configuration.md#log-output-that-nothing-reads)
- The frequency and error rate of `operation: C-FIND`
- The instance counts and failure rate of `operation: C-MOVE`
- Authentication errors from the token provider

### Security

The [security policy](../SECURITY.md#deployment-hardening) lists the controls to apply before production, including network limits on port 11112 and TLS for the DIMSE port.
