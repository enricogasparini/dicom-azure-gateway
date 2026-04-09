# Azure Setup Guide

This guide walks through setting up Azure Health Data Services with a DICOM service for use with this gateway.

## Prerequisites

- An Azure subscription
- Azure CLI installed (`az --version` to check)
- Sufficient permissions to create resources and assign RBAC roles

## 1. Create a Resource Group

```bash
az group create \
  --name rg-dicom-gateway \
  --location uksouth
```

Use whichever [Azure region](https://learn.microsoft.com/en-us/azure/healthcare-apis/healthcare-apis-faqs#what-regions-are-available) supports Azure Health Data Services.

## 2. Create a Health Data Services Workspace

```bash
az healthcareapis workspace create \
  --name myworkspace \
  --resource-group rg-dicom-gateway \
  --location uksouth
```

> **Note:** The Azure CLI extension `healthcareapis` may need to be installed first:
> ```bash
> az extension add --name healthcareapis
> ```

## 3. Create a DICOM Service

This can be done via the Azure Portal as the CLI support for DICOM service creation is limited:

1. Navigate to your Health Data Services workspace in the Azure Portal
2. Under **DICOM service**, select **+ Add DICOM service**
3. Enter a name (e.g. `mydicom`)
4. Select your preferred data storage option
5. Review and create

Once created, note the **Service URL** from the DICOM service overview page. It follows the format:

```
https://<workspace>-<service>.dicom.azurehealthcareapis.com
```

This URL is what you set as `DICOM_GATEWAY_DICOMWEB_BASE_URL`.

## 4. Configure Authentication

### Understanding Azure DICOM Authentication

Azure Health Data Services uses Microsoft Entra ID (Azure AD) for all authentication. The DICOM data plane has its own RBAC roles, separate from standard Azure resource roles.

**Important:** Having `Owner` or `Contributor` on the subscription or resource group is **not sufficient** for DICOM data access. You must explicitly assign a DICOM-specific data plane role.

### DICOM RBAC Roles

| Role | Permissions |
|---|---|
| **DICOM Data Owner** | Full read, write, and delete access to DICOM data |
| **DICOM Data Reader** | Read and search DICOM data only |

The gateway requires **DICOM Data Owner** for full functionality (C-STORE writes data, C-MOVE reads data).

### Assign the Role to a User (Local Development)

For local development using `az login`:

```bash
# Get the DICOM service resource ID
DICOM_ID=$(az resource list \
  --resource-type "Microsoft.HealthcareApis/workspaces/dicomservices" \
  --query "[?contains(name, 'mydicom')].id" -o tsv)

# Assign DICOM Data Owner to your user
az role assignment create \
  --assignee user@example.com \
  --role "DICOM Data Owner" \
  --scope "$DICOM_ID"
```

Then authenticate locally:

```bash
az login
```

The gateway's `DefaultAzureCredential` will pick up the Azure CLI credentials automatically.

### Create a Service Principal (Docker / Production)

For running the gateway in a container or non-interactive environment:

```bash
# Get the DICOM service resource ID
DICOM_ID=$(az resource list \
  --resource-type "Microsoft.HealthcareApis/workspaces/dicomservices" \
  --query "[?contains(name, 'mydicom')].id" -o tsv)

# Create a service principal with DICOM Data Owner
az ad sp create-for-rbac \
  --name "dicom-gateway-sp" \
  --role "DICOM Data Owner" \
  --scopes "$DICOM_ID"
```

This outputs credentials:

```json
{
  "appId": "<client-id>",
  "displayName": "dicom-gateway-sp",
  "password": "<client-secret>",
  "tenant": "<tenant-id>"
}
```

Pass these to the gateway as environment variables:

```bash
AZURE_TENANT_ID=<tenant-id>
AZURE_CLIENT_ID=<client-id>
AZURE_CLIENT_SECRET=<client-secret>
```

> **Security:** Store these credentials securely. Use Azure Key Vault or your platform's secrets management in production. Never commit them to source control.

### Use Managed Identity (Azure-Hosted Production)

When running the gateway on Azure (e.g. Azure Container Instances, AKS, Azure VMs), use managed identity for zero-secret authentication:

1. Enable system-assigned managed identity on your compute resource
2. Assign the **DICOM Data Owner** role to the managed identity:

```bash
# Get the managed identity principal ID
PRINCIPAL_ID=$(az container show \
  --name my-gateway-container \
  --resource-group rg-dicom-gateway \
  --query identity.principalId -o tsv)

# Assign the role
az role assignment create \
  --assignee "$PRINCIPAL_ID" \
  --role "DICOM Data Owner" \
  --scope "$DICOM_ID"
```

No `AZURE_*` environment variables are needed — `DefaultAzureCredential` detects managed identity automatically.

## 5. RBAC Propagation

Azure RBAC role assignments can take **up to 5 minutes** to propagate. If you receive `403 Forbidden` errors immediately after assigning a role, wait a few minutes and retry.

## 6. Verify the Setup

Once the DICOM service is created and RBAC is assigned, verify connectivity:

```bash
# Start the gateway
export DICOM_GATEWAY_DICOMWEB_BASE_URL=https://myworkspace-mydicom.dicom.azurehealthcareapis.com
dicom-gateway

# In another terminal, send a C-ECHO
python -m pynetdicom echoscu localhost 11112
```

A successful C-ECHO confirms:
- The gateway is running
- Azure authentication is working
- The DICOM service is reachable
- RBAC roles are correctly assigned

## 7. Clean Up Test Resources

If you created a service principal for testing, remove it when no longer needed:

```bash
az ad sp delete --id <client-id>
```

## Token Audience

The gateway requests tokens with the audience `https://dicom.healthcareapis.azure.com`. This is the standard audience for all Azure Health Data Services DICOM instances, regardless of region or subscription. You should not need to change this unless Microsoft modifies the service. The `DICOM_GATEWAY_AZURE_TOKEN_AUDIENCE` environment variable is available if needed.

## Further Reading

- [Azure Health Data Services DICOM overview](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/overview)
- [DICOMWeb Standard APIs with Azure](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicomweb-standard-apis-with-dicom-services)
- [Authentication and authorisation](https://learn.microsoft.com/en-us/azure/healthcare-apis/authentication-authorization)
- [DICOM Conformance Statement v2](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicom-services-conformance-statement-v2)
