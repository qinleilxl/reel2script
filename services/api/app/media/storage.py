from pathlib import Path
import boto3
from botocore.config import Config
from app.config import Settings
from app.errors import AppError


class Storage:
    def __init__(self, config: Settings):
        if not all(
            [
                config.r2_endpoint,
                config.r2_bucket,
                config.r2_access_key_id.get_secret_value(),
                config.r2_secret_access_key.get_secret_value(),
            ]
        ):
            raise AppError("STORAGE_UNCONFIGURED", "需要配置私有 R2 存储；不会改用公开或假媒体", 503)
        self.config, self.bucket = config, config.r2_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=config.r2_endpoint,
            aws_access_key_id=config.r2_access_key_id.get_secret_value(),
            aws_secret_access_key=config.r2_secret_access_key.get_secret_value(),
            region_name="auto",
            config=Config(
                signature_version="s3v4",
                connect_timeout=10,
                read_timeout=60,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def sign_get(self, key, ttl=None):
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=ttl or self.config.r2_signed_get_ttl_seconds,
        )

    def sign_put(self, key, content_type):
        return self.client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=900,
        )

    def head(self, key):
        try:
            return self.client.head_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.ClientError:
            raise AppError("INVALID_MEDIA", "私有存储中找不到上传对象，请重试上传", 409) from None

    def download(self, key, path: Path):
        response = self.client.get_object(Bucket=self.bucket, Key=key)
        size = 0
        with response["Body"] as stream, path.open("wb") as output:
            while data := stream.read(1024 * 1024):
                size += len(data)
                if size > self.config.max_file_bytes:
                    raise AppError("MEDIA_TOO_LARGE", "媒体超过单文件限额", 413)
                output.write(data)
        return size

    def upload(self, path, key, content_type):
        self.client.upload_file(str(path), self.bucket, key, ExtraArgs={"ContentType": content_type})

    def copy(self, source_key, key, content_type):
        self.client.copy_object(
            Bucket=self.bucket,
            Key=key,
            CopySource={"Bucket": self.bucket, "Key": source_key},
            ContentType=content_type,
            MetadataDirective="REPLACE",
        )

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def delete_prefix(self, prefix):
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            objects = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
            if objects:
                result = self.client.delete_objects(
                    Bucket=self.bucket, Delete={"Objects": objects, "Quiet": True}
                )
                if result.get("Errors"):
                    # S3 quiet mode still returns per-object failures in a successful HTTP response.
                    # Keep cleanup retryable; callers must not redact metadata or report ready yet.
                    raise AppError("STORAGE_DELETE_FAILED", "部分文件未能清理，请稍后重试", 502, True)

    def multipart(self, key, content_type, size):
        upload = self.client.create_multipart_upload(Bucket=self.bucket, Key=key, ContentType=content_type)
        part_size = 16 * 1024 * 1024
        count = (size + part_size - 1) // part_size
        return {"provider_upload_id": upload["UploadId"], "part_size": part_size, "part_count": count}

    def sign_parts(self, key, state):
        return [
            {
                "part_number": i,
                "url": self.client.generate_presigned_url(
                    "upload_part",
                    Params={
                        "Bucket": self.bucket,
                        "Key": key,
                        "UploadId": state["provider_upload_id"],
                        "PartNumber": i,
                    },
                    ExpiresIn=3600,
                ),
            }
            for i in range(1, state["part_count"] + 1)
        ]

    def complete_multipart(self, key, state, parts):
        numbers = [p.get("PartNumber") for p in parts]
        if sorted(numbers) != list(range(1, state["part_count"] + 1)) or not all(
            p.get("ETag") for p in parts
        ):
            raise AppError("INVALID_MEDIA", "分片不完整，不能合并上传", 409)
        self.client.complete_multipart_upload(
            Bucket=self.bucket,
            Key=key,
            UploadId=state["provider_upload_id"],
            MultipartUpload={"Parts": sorted(parts, key=lambda p: p["PartNumber"])},
        )

    def abort_multipart(self, key, state):
        self.client.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=state["provider_upload_id"])
