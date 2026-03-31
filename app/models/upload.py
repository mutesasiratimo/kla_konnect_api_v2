from enum import Enum
from typing import Optional

from pydantic import BaseModel


class UploadFileKind(str, Enum):
    image = "image"
    audio = "audio"
    video = "video"


class UploadFileRead(BaseModel):
    url: str
    file_type: UploadFileKind
    mime_type: Optional[str] = None
    filename: str
    size_bytes: int
