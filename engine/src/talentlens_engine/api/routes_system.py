import shutil

from fastapi import APIRouter, Depends

from .. import __version__
from ..ingest.ocr import find_tesseract
from ..state import EngineState
from .deps import engine

router = APIRouter()


@router.get("/health")
def health(state: EngineState = Depends(engine)) -> dict:
    body: dict = {
        "status": "ok",
        "version": __version__,
        "vault": {
            "initialized": state.vault.initialized,
            "unlocked": state.unlocked,
            "keychain": state.keychain_available,
            "demo": state.demo,
            "multi_user": state.vault.initialized and state.vault.multi_user,
            "user": state.current_user() if state.unlocked else None,
        },
    }
    if state.unlocked:
        body["database"] = {"schema": state.db.schema_version(), **state.db.capabilities()}
        body["tools"] = {
            "ocr": find_tesseract(state.settings().tesseract_path) is not None,
            "doc_conversion": bool(shutil.which("soffice") or shutil.which("libreoffice")),
        }
    return body
