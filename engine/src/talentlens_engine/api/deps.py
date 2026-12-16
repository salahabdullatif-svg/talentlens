from fastapi import Request

from ..state import EngineState


def engine(request: Request) -> EngineState:
    return request.app.state.engine
