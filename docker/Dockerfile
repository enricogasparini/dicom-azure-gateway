FROM python:3.12-slim AS builder

WORKDIR /build
COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.12-slim

LABEL org.opencontainers.image.source="https://github.com/enricogasparini/dicom-azure-gateway"
LABEL org.opencontainers.image.licenses="MIT"
LABEL org.opencontainers.image.description="DIMSE-to-DICOMWeb gateway for Azure Health Data Services"

RUN groupadd -r dicom && useradd -r -g dicom dicom

COPY --from=builder /install /usr/local

USER dicom

EXPOSE 11112 8080

ENTRYPOINT ["python", "-m", "dicom_gateway"]
