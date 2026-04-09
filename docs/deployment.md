# Deployment Guide

## Docker

### Building the Image

```bash
docker build -f docker/Dockerfile -t dicom-gateway:latest .
```

The Dockerfile uses a multi-stage build:
- **Builder stage:** Installs dependencies into a clean prefix
- **Runtime stage:** Copies only the installed packages into a `python:3.12-slim` base image, creates a non-root `dicom` user

The resulting image is minimal -- no build tools, no source code, no dev dependencies.

### Running with Docker

```bash
docker run -d \
  --name dicom-gateway \
  -p 11112:11112 \
  -p 8080:8080 \
  -e DICOM_GATEWAY_DICOMWEB_BASE_URL=https://workspace-service.dicom.azurehealthcareapis.com \
  -e AZURE_TENANT_ID=your-tenant-id \
  -e AZURE_CLIENT_ID=your-client-id \
  -e AZURE_CLIENT_SECRET=your-client-secret \
  dicom-gateway:latest
```

### Running with Docker Compose

```bash
cp .env.example .env
# Edit .env with your Azure DICOM service URL and credentials
docker compose -f docker/docker-compose.yml up -d
```

### C-MOVE Destinations in Docker

Mount the destinations file as a read-only volume:

```bash
docker run -d \
  --name dicom-gateway \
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

### Networking Considerations

The gateway listens on two ports:

| Port | Protocol | Purpose |
|---|---|---|
| 11112 | TCP (DIMSE) | DICOM association listener |
| 8080 | HTTP | Health check endpoint |

For C-MOVE, the gateway also makes **outbound** TCP connections to the move destination addresses. Ensure firewall rules allow this.

If the move destination is on the Docker host network, use `--add-host=host.docker.internal:host-gateway` or `--network=host`.

## Kubernetes

### Deployment Manifest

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
            httpGet:
              path: /readyz
              port: health
            initialDelaySeconds: 5
            periodSeconds: 10
          resources:
            requests:
              memory: "128Mi"
              cpu: "100m"
            limits:
              memory: "512Mi"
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

### Authentication with Managed Identity

When running on AKS, use workload identity or pod-managed identity for zero-secret authentication:

1. Enable workload identity on your AKS cluster
2. Create a user-assigned managed identity
3. Assign the **DICOM Data Owner** role to the managed identity (see [Azure Setup Guide](azure-setup.md))
4. Federate the managed identity with the Kubernetes service account
5. No `AZURE_*` environment variables needed -- `DefaultAzureCredential` detects it automatically

### C-MOVE Destinations via ConfigMap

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

Mount it in the deployment:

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

For a quick deployment without Kubernetes:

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

Then assign the DICOM Data Owner role to the container's managed identity (see [Azure Setup Guide](azure-setup.md)).

## Production Considerations

### Scaling

The gateway runs a single threaded association server. pynetdicom handles each association in its own thread, so concurrent connections from multiple modalities are supported. For high-throughput environments, consider running multiple gateway replicas behind a TCP load balancer.

### Logging

Use `DICOM_GATEWAY_LOG_FORMAT=json` in production for structured log aggregation. Set `DICOM_GATEWAY_LOG_LEVEL=INFO` to avoid logging PHI.

### Monitoring

The `/healthz` and `/readyz` endpoints provide basic health monitoring. For deeper observability, collect the structured JSON logs and monitor for:

- `operation: C-STORE` with error-level entries (STOW-RS failures)
- `operation: C-FIND` frequency and error rates
- `operation: C-MOVE` with instance counts and failure rates
- Authentication errors from the token provider

### Security

- The gateway does not store any DICOM data locally -- it forwards everything to Azure
- No credentials are embedded in the container image
- The container runs as a non-root user (`dicom`)
- Use network policies to restrict which hosts can connect to port 11112
- Use TLS termination at the load balancer level for the DIMSE port if required by your network policy (note: DICOM TLS is not natively supported by this gateway)
