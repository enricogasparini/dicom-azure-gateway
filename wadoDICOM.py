import requests
import argparse
import os

# Parse command-line arguments
parser = argparse.ArgumentParser(description='Retrieve a study from the Azure DICOM service.')
parser.add_argument('studyUID', help='The Study Instance UID of the study to retrieve.')
parser.add_argument('outputDir', help='The directory where the DICOM files should be saved.')
args = parser.parse_args()

# Azure AD details
tenant_id = '9042af83-37a5-46d1-8d09-d26fde7b91c4'
client_id = '07291842-a87b-4ac4-8963-28b83bd6f0f3'
client_secret = 'Vwl8Q~F8qqa6dZor352aMYM-rzQEu5G3PlvJNaub'
token_url = f'https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token'

# Set the headers and body for the token request
token_headers = {'Content-Type': 'application/x-www-form-urlencoded'}

token_body = {
    'client_id': client_id,
    'scope': 'https://dicom.healthcareapis.azure.com/.default',
    'client_secret': client_secret,
    'grant_type': 'client_credentials',
}

# Send the token request
token_response = requests.post(token_url, headers=token_headers, data=token_body)
token_response.raise_for_status()

# Extract the access token from the response
access_token = token_response.json()['access_token']

# Set the headers for the QIDO-RS and WADO-RS requests
headers = {
    'Authorization': f'Bearer {access_token}',
    'Accept': 'application/dicom+json',
}

# Azure DICOM service URL
dicom_service_url = 'https://corprdhealth-corprddicom.dicom.azurehealthcareapis.com/v2/studies'

# Send the QIDO-RS request to get the first page of instances within the study
qido_response = requests.get(f'{dicom_service_url}/{args.studyUID}/instances', headers=headers)
qido_response.raise_for_status()

# Initialize the list of instances
instances = []

# Initialize the offset
offset = 0

# Maximum number of instances to retrieve per request
limit = 100

while True:
    # Send the QIDO-RS request to get a subset of instances within the study
    qido_response = requests.get(f'{dicom_service_url}/{args.studyUID}/instances?offset={offset}&limit={limit}', headers=headers)
    qido_response.raise_for_status()

    # Add the instances from the current subset to the list
    current_instances = qido_response.json()
    instances.extend(current_instances)

    # If the number of instances in the current subset is less than the limit, then there are no more instances to retrieve
    if len(current_instances) < limit:
        break

    # Increase the offset by the limit for the next request
    offset += limit

# For each instance, send a WADO-RS request to retrieve the instance and save it to a DICOM file
for instance in instances:
    instance_uid = instance['00080018']['Value'][0]
    wado_headers = {
        'Authorization': f'Bearer {access_token}',
        # Request the instance in the original transfer syntax
        'Accept': 'application/dicom; transfer-syntax=*',
    }
    wado_response = requests.get(f'{dicom_service_url}/{args.studyUID}/series/{instance["0020000E"]["Value"][0]}/instances/{instance_uid}', headers=wado_headers)
    wado_response.raise_for_status()
    with open(os.path.join(args.outputDir, f'{instance_uid}.dcm'), 'wb') as f:
        f.write(wado_response.content)