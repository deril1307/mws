# type: ignore
import uuid
import cloudinary.uploader
from werkzeug.utils import secure_filename

from utils.helpers import allowed_file


def upload_files_to_cloudinary(uploaded_files, folder_prefix):
    """Upload allowed files to Cloudinary and return list of attachment metadata dicts."""
    uploaded_items = []
    for file in uploaded_files:
        if file and allowed_file(file.filename):
            original_filename = secure_filename(file.filename)
            upload_result = cloudinary.uploader.upload(
                file,
                public_id=f"{folder_prefix}/{uuid.uuid4()}",
                resource_type="auto",
            )
            uploaded_items.append(
                {
                    "original_filename": original_filename,
                    "public_id": upload_result.get("public_id"),
                    "file_url": upload_result.get("secure_url"),
                }
            )
    return uploaded_items


def delete_cloudinary_asset(public_id):
    """Remove an uploaded asset from Cloudinary by public_id."""
    return cloudinary.uploader.destroy(public_id)
