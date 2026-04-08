import os
import pydicom
import numpy as np

source_dir = r'C:\_TEMP\ANON\IN'
dest_dir = r'C:\_TEMP\ANON\OUT'

# Ensure destination directory exists
os.makedirs(dest_dir, exist_ok=True)

for filename in os.listdir(source_dir):
    if filename.endswith('.dcm'):
        # Read the DICOM file
        ds = pydicom.dcmread(os.path.join(source_dir, filename))
        
        # Decompress the pixel data if it is compressed
        if ds.file_meta.TransferSyntaxUID not in pydicom.uid.UncompressedPixelTransferSyntaxes:
            ds.decompress()
        
        # Replace the pixel data with a single pixel image
        if "PixelData" in ds:
            ds.PixelData = np.zeros((1, 1), dtype=np.uint16).tobytes()
            ds.Rows = 1
            ds.Columns = 1
            ds.SamplesPerPixel = 1
        
        # Write the modified DICOM file to the destination directory
        pydicom.dcmwrite(os.path.join(dest_dir, filename), ds, write_like_original=False)