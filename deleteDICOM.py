import requests
import sys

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

# Set the headers for the DELETE request
delete_headers = {
    'Authorization': f'Bearer {access_token}',
}

# Azure DICOM service URL
dicom_service_url = 'https://corprdhealth-corprddicom.dicom.azurehealthcareapis.com/v2/studies'

# Get the study UID from the command-line arguments
study_uid = sys.argv[1]

# Send the DELETE request
delete_response = requests.delete(f'{dicom_service_url}/{study_uid}', headers=delete_headers)
delete_response.raise_for_status()

# Print the response
print(delete_response.status_code)