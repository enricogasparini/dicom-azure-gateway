---
type: how-to
audience: Cloud engineers who create the Azure DICOM service and give the gateway access to it
---

# Azure setup

Follow these steps to create a DICOM service in Azure Health Data Services and give the gateway access to it.

## Prerequisites

- An Azure subscription
- Azure CLI installed (`az --version` to check)
- Permission to create resources and to assign RBAC (role-based access control) roles

## 1. Create a resource group

```bash
az group create \
  --name rg-dicom-gateway \
  --location uksouth
```

Use whichever [Azure region](https://learn.microsoft.com/en-us/azure/healthcare-apis/healthcare-apis-faqs#what-regions-are-available) supports Azure Health Data Services.

## 2. Create a Health Data Services workspace

If the Azure CLI does not have the `healthcareapis` extension, install it first:

```bash
az extension add --name healthcareapis
```

Then create the workspace:

```bash
az healthcareapis workspace create \
  --name myworkspace \
  --resource-group rg-dicom-gateway \
  --location uksouth
```

## 3. Create a DICOM service

Use the Azure portal, because the CLI has limited support for creating a DICOM service:

1. Go to your Health Data Services workspace in the Azure portal
2. Under **DICOM service**, select **+ Add DICOM service**
3. Enter a name, such as `mydicom`
4. Select your preferred data storage option
5. Review and create

When Azure has created the service, note the **Service URL** from its overview page. It follows this format:

```
https://<workspace>-<service>.dicom.azurehealthcareapis.com
```

Set `DICOM_GATEWAY_DICOMWEB_BASE_URL` to this URL.

## 4. Configure authentication

Azure Health Data Services uses Microsoft Entra ID (formerly Azure AD) for all authentication. The DICOM data plane has its own RBAC roles, separate from standard Azure resource roles.

Having `Owner` or `Contributor` on the subscription or resource group is **not sufficient** for DICOM data access. You must assign one of the DICOM data plane roles:

| Role | Permissions | Operations it allows |
|---|---|---|
| **DICOM Data Owner** | Full read, write and delete access to DICOM data | All four |
| **DICOM Data Reader** | Read and search DICOM data only | C-ECHO, C-FIND and C-MOVE |

The gateway needs **DICOM Data Owner** for full functionality, because C-STORE writes data. The commands below assign that role. Use **DICOM Data Reader** in its place if you do not need C-STORE.

### Assign the role to a user (local development)

Assign the role to the account that you use with `az login`:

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

The gateway uses the Azure CLI credentials automatically.

### Create a service principal (Docker and production)

Create a service principal to run the gateway in a container or another non-interactive environment:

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

The last command outputs credentials:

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

Store these credentials securely. Use Azure Key Vault or the secrets management on your platform in production, and never commit them to source control.

### Use managed identity (Azure-hosted production)

Use managed identity when the gateway runs on Azure Container Instances, AKS or Azure VMs, so that it needs no secrets:

1. Enable system-assigned managed identity on your compute resource.
2. Assign the **DICOM Data Owner** role to that identity. This example uses Azure Container Instances, and takes `DICOM_ID` from the steps above:

```bash
# Get the managed identity principal ID
PRINCIPAL_ID=$(az container show \
  --name dicom-gateway \
  --resource-group rg-dicom-gateway \
  --query identity.principalId -o tsv)

# Assign the role
az role assignment create \
  --assignee "$PRINCIPAL_ID" \
  --role "DICOM Data Owner" \
  --scope "$DICOM_ID"
```

You do not need any `AZURE_*` environment variables, because `DefaultAzureCredential` detects managed identity automatically.

## 5. Wait for the role to take effect

Azure RBAC role assignments can take **up to 5 minutes** to propagate. If you receive `403 Forbidden` errors immediately after assigning a role, wait a few minutes and retry.

## 6. Verify the setup

Start the gateway, then check connectivity and access from another terminal:

```bash
# Start the gateway
export DICOM_GATEWAY_DICOMWEB_BASE_URL=https://myworkspace-mydicom.dicom.azurehealthcareapis.com
dicom-gateway

# In another terminal, send a C-ECHO
python -m pynetdicom echoscu localhost 11112

# Then run a C-FIND
python -m pynetdicom findscu localhost 11112 \
  -k QueryRetrieveLevel=STUDY \
  -k StudyInstanceUID
```

A successful C-ECHO confirms three things:

- The gateway is running
- The gateway can get an Azure access token
- Something answers at the service URL

It does not confirm the role assignment, because the gateway counts a `403` answer as reachable. A C-FIND that ends in success, even with no results, confirms that the identity can read.

## 7. Clean up test resources

If you created a service principal for testing, remove it when you no longer need it:

```bash
az ad sp delete --id <client-id>
```

## Further reading

- [Azure Health Data Services DICOM overview](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/overview)
- [DICOMWeb Standard APIs with Azure](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicomweb-standard-apis-with-dicom-services)
- [Authentication and authorisation](https://learn.microsoft.com/en-us/azure/healthcare-apis/authentication-authorization)
- [DICOM Conformance Statement v2](https://learn.microsoft.com/en-us/azure/healthcare-apis/dicom/dicom-services-conformance-statement-v2)
