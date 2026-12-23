import shutil
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.backup import backup_database, backup_full
from app.db.models import Tag
from app.db.session import get_db
from app.logging_utils import read_log_tail
from app.schemas.backup import BackupOut, BackupRequest, HealthOut
from app.schemas.system import (
    BackupFullRequest, LegacyImportRequest, ModelSlot, OrphanCleanRequest, PipelineDefaults,
    PipelineDefaultsOut, StorageSummaryOut,
)
from app.services import maintenance_service, training_export_service
from app.services.pipeline_defaults_service import defaults_output, load_defaults, save_defaults


router = APIRouter(tags=["system"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.get("/system/pipeline-defaults", response_model=PipelineDefaultsOut)
def get_pipeline_defaults(request: Request):
    return defaults_output(load_defaults(request.app.state.settings))


@router.put("/system/pipeline-defaults", response_model=PipelineDefaultsOut)
def put_pipeline_defaults(payload: PipelineDefaults, request: Request):
    return save_defaults(request.app.state.settings, payload)


@router.get("/health", response_model=HealthOut)
def health(db: Db):
    try:
        db.execute(select(Tag.id).limit(1))
    except SQLAlchemyError as error:
        raise HTTPException(503, "数据库尚未就绪") from error
    return {"status": "ok", "db_ready": True, "version": "0.1.0"}


@router.post("/system/backup", response_model=BackupOut)
def backup(payload: BackupRequest, request: Request):
    try:
        return backup_database(request.app.state.settings.db_path, payload.target_dir)
    except (ValueError, FileExistsError, sqlite3.DatabaseError) as error:
        raise HTTPException(400, str(error)) from error
    except OSError as error:
        raise HTTPException(500, "无法写入备份目录") from error


@router.get("/system/storage-summary", response_model=StorageSummaryOut)
def storage_summary(request: Request, db: Db):
    return maintenance_service.storage_summary(db, request.app.state.settings)


@router.get("/system/logs")
def logs(request: Request, lines: Annotated[int, Query(ge=1, le=500)] = 100):
    path = request.app.state.settings.log_path
    return {"log_path": str(path), "lines": read_log_tail(path, lines)}


@router.post("/system/backup-full")
@maintenance_service.guard_clip_artifacts
def full_backup(payload: BackupFullRequest, request: Request):
    try:
        directory = maintenance_service.writable_path(payload.target_dir)
        return backup_full(request.app.state.settings, directory, payload.include_files)
    except (ValueError, sqlite3.DatabaseError) as error:
        raise HTTPException(400, str(error)) from error
    except OSError as error:
        raise HTTPException(500, "无法完成备份") from error


@router.get("/system/orphans")
def orphans(request: Request, db: Db):
    return maintenance_service.list_orphans(db, request.app.state.settings)


@router.post("/system/orphans/clean")
def clean_orphans(payload: OrphanCleanRequest, request: Request, db: Db):
    try:
        return maintenance_service.clean_orphans(db, request.app.state.settings, payload.relative_paths)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get("/system/models")
def models():
    return maintenance_service.model_status()


@router.post("/system/models/upload")
def upload_model(slot: Annotated[ModelSlot, Form()], model_file: Annotated[UploadFile, File()],
                 meta_file: Annotated[UploadFile | None, File()] = None):
    try:
        return maintenance_service.install_model(slot, model_file, meta_file)
    except (OSError, ValueError) as error:
        raise HTTPException(422, str(error)) from error


@router.post("/system/legacy-import")
def legacy_import(payload: LegacyImportRequest, request: Request, db: Db):
    try:
        return maintenance_service.import_legacy(db, request.app.state.settings,
                                                 payload.legacy_dir, payload.dry_run)
    except (OSError, ValueError, sqlite3.DatabaseError) as error:
        raise HTTPException(422, str(error)) from error


@router.get("/system/whistle-dataset/preview")
def preview_whistle_dataset(request: Request, db: Db):
    return training_export_service.preview_whistle_dataset(db, request.app.state.settings)


@router.get("/system/whistle-dataset/export")
def export_whistle_dataset(request: Request, db: Db):
    zip_path, work_dir, filename = training_export_service.build_whistle_dataset_zip(
        db, request.app.state.settings,
    )
    return FileResponse(
        zip_path,
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(shutil.rmtree, work_dir, True),
    )
