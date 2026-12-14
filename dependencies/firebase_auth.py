import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import app_check, exceptions
from firebase_admin.auth import verify_id_token

from dependencies.users import create_user, get_user_data, upgrade_guest

bearer = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)

UNVERIFIED_ROUTES = {"POST /users/", "GET /users/me", "PUT /users/me"}
SECURE_ROUTES = {"POST /users/", "POST /vinyls/", "GET /vinyls/album/{master_id}", "GET /vinyls/release/{release_id}", "GET /vinyls/search"}
ADMIN_ROUTES = {"GET /users/", "GET /users/{uid}", "DELETE /users/{uid}"}

def verify_user(request: Request, token: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> dict:
    route = request.scope.get("route")
    method = request.scope.get("method")
    is_secure_route = bool(route and f"{method} {route.path}" in SECURE_ROUTES)
    is_admin_route = bool(route and f"{method} {route.path}" in ADMIN_ROUTES)

    try:
        if not token:
            raise ValueError("No token")
        user = verify_id_token(token.credentials, clock_skew_seconds=60, check_revoked=(is_secure_route or is_admin_route))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Error occurred while verifying user token: {e}")

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid/Missing credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    is_guest = user.get("firebase", {}).get("sign_in_provider") == "anonymous"
    user_data = get_user_data(user["uid"])

    if is_admin_route and (not user_data or not user_data.admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this resource",
        )

    if (not route or f"{method} {route.path}" != "POST /users/") and not user_data:
        create_user(
            uid=user["uid"],
            email=user.get("email", ""),
            is_guest=is_guest
        )

    if user_data and not user_data.email and not is_guest and user.get("email"):
        user_data = user_data.model_copy(update=upgrade_guest(user["uid"], user["email"]))

    is_exempt_route = bool(route and f"{method} {route.path}" in UNVERIFIED_ROUTES)
    if not is_guest and not is_exempt_route and not user.get("email_verified"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email not verified",
        )

    request.state.uid = user["uid"]
    user["is_guest"] = is_guest
    user["user_data"] = user_data.model_dump() if user_data else None

    return user

VerifyUserDep = Annotated[dict, Depends(verify_user)]

def verify_app_check(request: Request):
    try:
        app_check_token = request.headers.get("x-firebase-appcheck", "")
        app_check.verify_token(app_check_token)
    except ValueError as e:
        logger.warning(e)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your request could not be verified. Please try again later.",
        )
    except exceptions.FirebaseError:
        logger.exception("A Firebase error occurred while verifying the app check token")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Your request could not be verified. Please try again later.",
        )
