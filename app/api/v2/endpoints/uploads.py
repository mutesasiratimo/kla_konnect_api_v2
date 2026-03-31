from pathlib import Path
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.auth.deps import get_current_user_id
from app.models.upload import UploadFileKind, UploadFileRead


router = APIRouter(prefix="/uploads", tags=["uploads"])

_UPLOAD_ROOT = Path(__file__).resolve().parents[4] / "static" / "uploads"
_ALLOWED_MIME_PREFIX = {
    UploadFileKind.image: "image/",
    UploadFileKind.audio: "audio/",
    UploadFileKind.video: "video/",
}


def _infer_file_type(mime_type: Optional[str], filename: Optional[str]) -> UploadFileKind:
    mt = (mime_type or "").lower()
    if mt.startswith("image/"):
        return UploadFileKind.image
    if mt.startswith("audio/"):
        return UploadFileKind.audio
    if mt.startswith("video/"):
        return UploadFileKind.video

    fn = (filename or "").lower()
    if fn.endswith((".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic")):
        return UploadFileKind.image
    if fn.endswith((".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac")):
        return UploadFileKind.audio
    if fn.endswith((".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v")):
        return UploadFileKind.video
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unable to infer file type. Provide file_type (image|audio|video).",
    )


@router.post("/file", response_model=UploadFileRead, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    file_type: Optional[UploadFileKind] = Form(None),
    _user_id: str = Depends(get_current_user_id),
) -> UploadFileRead:
    if not file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File name is required.")

    inferred = file_type or _infer_file_type(file.content_type, file.filename)
    required_prefix = _ALLOWED_MIME_PREFIX[inferred]
    if file.content_type and not file.content_type.lower().startswith(required_prefix):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File MIME type must start with {required_prefix} for {inferred.value}.",
        )

    ext = Path(file.filename).suffix.lower()
    if len(ext) > 10:
        ext = ""

    storage_dir = _UPLOAD_ROOT / inferred.value
    storage_dir.mkdir(parents=True, exist_ok=True)

    saved_name = f"{uuid.uuid4().hex}{ext}"
    out_path = storage_dir / saved_name

    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    out_path.write_bytes(content)

    rel_url = f"/static/uploads/{inferred.value}/{saved_name}"
    return UploadFileRead(
        url=rel_url,
        file_type=inferred,
        mime_type=file.content_type,
        filename=file.filename,
        size_bytes=len(content),
    )
