import os
import pydicom
import requests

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

# Make the token request
token_response = requests.post(token_url, headers=token_headers, data=token_body)
token_response.raise_for_status()  # Raise exception if the request failed

# Extract the access token from the response
access_token = token_response.json()['access_token']

# Azure DICOM service details
dicom_service_url = 'https://corprdhealth-corprddicom.dicom.azurehealthcareapis.com/v2/studies'

# DICOM directory path
dicom_dir_path = r'C:\_TEMP\ANON\OUT'

# Set the headers for the STOW request
headers = {
    'Accept': 'application/dicom+json',
    'Content-Type': 'application/dicom',
    'Authorization': 'Bearer ' + access_token,
}

# Iterate over all DICOM files in the directory and its subdirectories
for root, dirs, files in os.walk(dicom_dir_path):
    for filename in files:
        if filename.endswith(".dcm"):
            # Read DICOM file
            dicom_file = pydicom.dcmread(os.path.join(root, filename))

            # Convert DICOM to bytes
            dicom_bytes = pydicom.filebase.DicomBytesIO()
            dicom_file.save_as(dicom_bytes)

            # Upload DICOM bytes to Azure DICOM service using DICOMweb STOW
            response = requests.post(dicom_service_url, headers=headers, data=dicom_bytes.getvalue())

            # Check the response
            if response.status_code != 200:
                print(f'Error uploading {filename}: {response.status_code}, {response.text}')