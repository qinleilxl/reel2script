"""Verify private R2 behavior without printing a signed URL or any credentials."""

import argparse
from pathlib import Path
import tempfile
import uuid
import httpx
from app.config import settings
from app.media.storage import Storage

parser = argparse.ArgumentParser()
parser.add_argument("--configure-cors", action="store_true")
args = parser.parse_args()
config = settings()
storage = Storage(config)
origins = list({config.public_web_origin, "http://localhost:5173", "http://127.0.0.1:5173"})
try:
    cors = storage.client.get_bucket_cors(Bucket=storage.bucket).get("CORSRules", [])
except storage.client.exceptions.ClientError as error:
    if error.response["Error"]["Code"] not in ("NoSuchCORSConfiguration", "NoSuchCORS"):
        raise
    cors = []
if args.configure_cors:
    # Preserve unrelated rules. Development origins are explicit, never wildcard + credentials.
    cors = [r for r in cors if r.get("ID") != "reel2script-direct-upload"]
    cors.append(
        {
            "ID": "reel2script-direct-upload",
            "AllowedOrigins": origins,
            "AllowedMethods": ["GET", "HEAD", "PUT"],
            "AllowedHeaders": ["Content-Type", "Range", "If-None-Match"],
            "ExposeHeaders": ["ETag", "Content-Length", "Content-Range"],
            "MaxAgeSeconds": 3600,
        }
    )
    storage.client.put_bucket_cors(Bucket=storage.bucket, CORSConfiguration={"CORSRules": cors})
key = f"spikes/storage-check/{uuid.uuid4()}.bin"
with tempfile.TemporaryDirectory() as directory:
    file = Path(directory) / "test.bin"
    file.write_bytes(b"reel2script-range-test")
    try:
        storage.upload(file, key, "application/octet-stream")
        response = httpx.get(storage.sign_get(key), headers={"Range": "bytes=0-3"}, timeout=30)
        assert response.status_code == 206 and response.content == b"reel"
        print(
            {
                "private_r2_upload": True,
                "range_status": response.status_code,
                "cors_origins": origins if args.configure_cors else "not_changed",
            }
        )
    finally:
        storage.delete(key)
