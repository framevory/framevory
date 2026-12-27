from fastapi import APIRouter

from framevory.storage.external import S3Credentials, S3Settings
from framevory.uploads.storage import BucketTarget, ExistingFiles, UploadStorageView
from framevory_api.deps import Db, Member, ServicesDep
from framevory_api.storage_schemas import (
    InternalStorageIn,
    UploadBucketIn,
    UploadBucketReport,
    UploadStorageIn,
    UploadStorageOut,
    UploadStorageType,
)

router = APIRouter(prefix="/orgs/{org_id}/upload-storage", tags=["uploads"])


def _out(view: UploadStorageView) -> UploadStorageOut:
    """Describe the upload storage without its keys."""
    settings = view.settings
    return UploadStorageOut(
        type=UploadStorageType.EXTERNAL if settings else UploadStorageType.INTERNAL,
        endpoint=str(settings.endpoint) if settings else None,
        region=settings.region if settings else None,
        bucket=settings.bucket if settings else None,
        path_style=settings.path_style if settings else None,
        files_elsewhere=view.files_elsewhere,
        external_files=view.external_files,
        moving=view.moving,
    )


def _target(body: UploadBucketIn) -> BucketTarget:
    """Read the bucket and its optional keys from a request."""
    return BucketTarget(
        S3Settings(
            endpoint=body.endpoint,
            region=body.region,
            bucket=body.bucket,
            path_style=body.path_style,
        ),
        S3Credentials(access_key=body.access_key, secret_key=body.secret_key)
        if body.access_key is not None and body.secret_key is not None
        else None,
    )


@router.get("")
async def get_upload_storage(access: Member, services: ServicesDep, db: Db) -> UploadStorageOut:
    """Return where new uploads go; admins only."""
    return _out(await services.upload_storage.view(db, access))


@router.post("/check")
async def check_upload_bucket(
    body: UploadBucketIn, access: Member, services: ServicesDep, db: Db
) -> UploadBucketReport:
    """Test a bucket with a small object that Framevory deletes again; admins only."""
    report = await services.upload_storage.check(db, access, _target(body))
    return UploadBucketReport(
        movable_files=report.movable_files,
        existing_files=report.existing_files,
        existing_more=report.existing_more,
        already_source=report.already_source,
    )


@router.put("")
async def set_upload_storage(
    body: UploadStorageIn, access: Member, services: ServicesDep, db: Db
) -> UploadStorageOut:
    """Select where new uploads go and optionally move the older ones; admins only."""
    if isinstance(body, InternalStorageIn):
        view = await services.upload_storage.use_internal(
            db, access, move_uploads=body.move_uploads
        )
        return _out(view)
    existing = body.add_existing
    view = await services.upload_storage.use_bucket(
        db,
        access,
        _target(body),
        move_uploads=body.move_uploads,
        existing=ExistingFiles(existing.access, existing.group_ids) if existing else None,
    )
    return _out(view)
