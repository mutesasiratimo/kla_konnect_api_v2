from fastapi import APIRouter

router = APIRouter()


@router.get("/", summary="Greet")
async def greet() -> dict[str, str]:
    """
    Basic healthcheck / welcome endpoint.

    Mirrors the legacy `/` route while clearly indicating that this is v2.
    """
    return {"message": "Welcome to the Kla Konnect Incident Reporting Platform API v2"}

