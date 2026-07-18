from __future__ import annotations

from fastapi import APIRouter

from app.connectors import default_connector_registry
from app.connectors.documents import document_connector_status
from app.schemas.connectors import ConnectorListResponse, ConnectorResponse

router = APIRouter(prefix="/connectors", tags=["connectors"])


@router.get("", response_model=ConnectorListResponse)
def list_connectors() -> ConnectorListResponse:
    registry = default_connector_registry()
    return ConnectorListResponse(
        items=[
            ConnectorResponse(
                name=connector.name,
                source_type=connector.source_type,
                risk_level=connector.risk_level,
                **document_connector_status(connector.name),
            )
            for connector in registry.list()
        ]
    )
