"""
auth.py
-------
Handles Google OAuth login for Eve.

Flow:
    1. User visits /auth/login  → redirected to Google
    2. Google redirects back to /auth/callback with a code
    3. We exchange the code for user info (name, email, picture)
    4. We create or find the user in PostgreSQL
    5. We issue a JWT token and redirect to the frontend
    6. Frontend stores the token and sends it with every request

Every protected API route uses get_current_user() as a dependency
to identify who is making the request.
"""

import os
import httpx
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from database import get_db
from models import User

load_dotenv()

# ── Config ────────────────────────────────────────────────────────────────────

GOOGLE_CLIENT_ID     = os.getenv("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
SECRET_KEY           = os.getenv("SECRET_KEY")
FRONTEND_URL         = os.getenv("FRONTEND_URL", "http://localhost:5173")

# Where Google sends the user back after they log in
# Must exactly match what you registered in Google Cloud Console
REDIRECT_URI = "http://localhost:8000/auth/callback"

# JWT settings
ALGORITHM        = "HS256"
TOKEN_EXPIRE_DAYS = 30   # users stay logged in for 30 days

# Google OAuth endpoints
GOOGLE_AUTH_URL  = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USER_URL  = "https://www.googleapis.com/oauth2/v3/userinfo"

router = APIRouter(prefix="/auth", tags=["auth"])


# ── JWT helpers ───────────────────────────────────────────────────────────────

def create_access_token(user_id: int) -> str:
    """
    Creates a signed JWT containing the user's database ID.
    The frontend stores this and sends it as a Bearer token.
    """
    expire = datetime.now(timezone.utc) + timedelta(days=TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": str(user_id),
        "exp": expire,
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> int | None:
    """
    Decodes a JWT and returns the user_id, or None if invalid/expired.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = payload.get("sub")
        if user_id is None:
            return None
        return int(user_id)
    except JWTError:
        return None


# ── FastAPI dependency: get current user ──────────────────────────────────────

def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """
    FastAPI dependency used in every protected route.

    Reads the JWT from:
      1. Authorization header: "Bearer <token>"
      2. Query parameter: ?token=<token>  (useful for SSE streams)

    Returns the User object or raises 401.

    Usage:
        @app.get("/api/something")
        def my_route(current_user: User = Depends(get_current_user)):
            # current_user.id is now available
            ...
    """
    token = None

    # Try Authorization header first
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1]

    # Fall back to query param (needed for SSE streaming endpoints)
    if not token:
        token = request.query_params.get("token")

    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    user_id = decode_access_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    return user


# ── OAuth routes ──────────────────────────────────────────────────────────────

@router.get("/login")
def login():
    """
    Step 1: Redirect the user to Google's login page.
    The frontend just navigates to http://localhost:8000/auth/login
    """
    params = {
        "client_id":     GOOGLE_CLIENT_ID,
        "redirect_uri":  REDIRECT_URI,
        "response_type": "code",
        "scope":         "openid email profile",
        "access_type":   "offline",
        "prompt":        "select_account",   # always show account picker
    }
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return RedirectResponse(url=f"{GOOGLE_AUTH_URL}?{query}")


@router.get("/callback")
async def callback(code: str, db: Session = Depends(get_db)):
    """
    Step 2: Google redirects here with a one-time code.
    We exchange it for user info, create/find the user, issue a JWT,
    and redirect to the frontend with the token.
    """
    async with httpx.AsyncClient() as client:

        # Exchange the code for an access token
        token_response = await client.post(GOOGLE_TOKEN_URL, data={
            "code":          code,
            "client_id":     GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri":  REDIRECT_URI,
            "grant_type":    "authorization_code",
        })

        if token_response.status_code != 200:
            raise HTTPException(
                status_code=400,
                detail=f"Failed to get token from Google: {token_response.text}"
            )

        token_data    = token_response.json()
        access_token  = token_data.get("access_token")

        # Use the access token to get the user's Google profile
        user_response = await client.get(
            GOOGLE_USER_URL,
            headers={"Authorization": f"Bearer {access_token}"}
        )

        if user_response.status_code != 200:
            raise HTTPException(
                status_code=400,
                detail="Failed to get user info from Google"
            )

        google_user = user_response.json()

    # Extract user info from Google's response
    google_id   = google_user.get("sub")       # Google's unique user ID
    email       = google_user.get("email")
    name        = google_user.get("name")
    picture_url = google_user.get("picture")

    if not google_id or not email:
        raise HTTPException(status_code=400, detail="Incomplete user info from Google")

    # Find existing user or create a new one
    user = db.query(User).filter(User.google_id == google_id).first()

    if not user:
        # First time this person has logged in — create their account
        user = User(
            google_id   = google_id,
            email       = email,
            name        = name,
            picture_url = picture_url,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        print(f"✓ New user created: {email}")
    else:
        # Returning user — update their name/picture in case it changed
        user.name        = name
        user.picture_url = picture_url
        db.commit()
        print(f"✓ Returning user: {email}")

    # Issue a JWT for this user
    jwt_token = create_access_token(user.id)

    # Redirect to frontend with the token as a query param
    # The frontend reads this once, stores it, then uses it for all API calls
    return RedirectResponse(
        url=f"{FRONTEND_URL}/auth/success?token={jwt_token}"
    )


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    """
    Returns the currently logged-in user's basic info.
    The frontend calls this on startup to check if the token is still valid.
    """
    return {
        "id":          current_user.id,
        "email":       current_user.email,
        "name":        current_user.name,
        "picture_url": current_user.picture_url,
    }


@router.get("/logout")
def logout():
    """
    Logout is handled client-side by deleting the token.
    This endpoint exists so the frontend has a URL to call.
    """
    return {"message": "Logged out. Delete your token on the client side."}