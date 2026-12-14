from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from firebase_admin import firestore
from google.cloud.firestore import SERVER_TIMESTAMP, DocumentReference, Query
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel

from dependencies.firebase_auth import VerifyUserDep, verify_app_check
from dependencies.image_colors import get_top_colors
from dependencies.limiter import limiter
from routers.discogs import get_discogs_album, get_discogs_release
from schemas.vinyls import (
    Vinyl,
    VinylCreate,
    VinylPlay,
    VinylPlayCreate,
    VinylPlayResponse,
    VinylPlaysResponse,
    VinylResponse,
    VinylUpdate,
)

router = APIRouter(
    prefix="/vinyls",
    tags=["Vinyls"],
    dependencies=[Depends(verify_app_check)]
)

def db():
    return firestore.client()

VINYLS = "vinyls"
VINYL_PLAYS = "vinyl_plays"

def get_vinyl_count(user_id):
    count = (
        db().collection(VINYLS)
        .where(filter=FieldFilter("user_id", "==", user_id))
        .where(filter=FieldFilter("deleted", "==", False))
        .count()
        .get()
    )

    return count[0][0].value

@router.post("/", status_code=status.HTTP_201_CREATED)
@limiter.shared_limit("50/minute", scope="discogs_group", key_func=lambda: "discogs", cost=2)
@limiter.limit("10/minute")
def add_vinyl(request: Request, data: VinylCreate, user: VerifyUserDep, response: Response) -> VinylResponse:
    user_data = user.get("user_data")
    if not user_data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="There was an error retrieving your user data. Please try again later."
        )

    vinyl_limit = user_data.get("vinyl_limit", 1000)
    if get_vinyl_count(user["uid"]) >= vinyl_limit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Vinyl limit reached. Please delete some vinyls before adding more.",
        )

    discogs_release = get_discogs_release(data.release_id)
    if not discogs_release:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid release_id. No release found")
    discogs_album = get_discogs_album(discogs_release.master_id)

    vinyl = Vinyl(
        user_id = user["uid"],
        discogs_release_id = discogs_release.id,
        discogs_master_id = discogs_release.master_id,
        album = discogs_release.album,
        artist = discogs_release.artist,
        n_sides = discogs_release.n_sides,
        disc_color_text = discogs_release.disc_color_text,
        published = discogs_album and discogs_album.published or discogs_release.published,
        genres = discogs_release.genres,
        tracks = discogs_release.tracks,
        image_url = discogs_album and discogs_album.image_url or discogs_release.image_url,
        release_image_url = discogs_release.image_url,
        album_image_url = discogs_album and discogs_album.image_url,
        album_colors = get_top_colors(discogs_album and discogs_album.image_url or discogs_release.image_url),
        deleted = False,
    )

    doc_ref = db().collection(VINYLS).document()
    vinyl_data = {
        **vinyl.model_dump(),
        "created_at": SERVER_TIMESTAMP,
    }
    doc_ref.create(vinyl_data)
    saved_vinyl = doc_ref.get().to_dict()

    return VinylResponse.model_validate(saved_vinyl | { "id": doc_ref.id })

@router.get("/")
@limiter.limit("60/minute")
def list_vinyls(request: Request, user: VerifyUserDep) -> list[VinylResponse]:
    docs = (
        db().collection(VINYLS)
        .where(filter=FieldFilter("user_id", "==", user["uid"]))
        .where(filter=FieldFilter("deleted", "==", False))
        .stream()
    )
    result = [VinylResponse.model_validate(doc.to_dict() | { "id": doc.id }) for doc in docs]

    return result

@router.get("/activity")
@limiter.limit("60/minute")
def get_user_plays(request: Request, user: VerifyUserDep) -> list[VinylPlayResponse]:
    play_docs = (
        db().collection(VINYL_PLAYS)
        .where(filter=FieldFilter("user_id", "==", user["uid"]))
        .order_by("timestamp", direction=Query.DESCENDING)
        .limit(1000)
        .stream()
    )

    plays = [
        {
            "play_id": doc.id,
            "vinyl_id": d["vinyl_id"],
            "sides": d["sides"],
            "timestamp": d["timestamp"],
        }
        for doc in play_docs
        for d in [doc.to_dict()]
    ]
    if not plays:
        return []

    vinyl_docs = (
        db().collection(VINYLS)
        .where(filter=FieldFilter("user_id", "==", user["uid"]))
        .stream()
    )
    vinyl_map = {}
    for v in vinyl_docs:
        vinyl_map[v.id] = v.to_dict()

    result = []
    for play in plays:
        vinyl = vinyl_map.get(play["vinyl_id"])
        if vinyl is None:
            continue
        result.append(VinylPlayResponse.model_validate({
            "album": vinyl["album"],
            "artist": vinyl["artist"],
            "n_sides": vinyl["n_sides"],
            "image_url": vinyl["image_url"],
            "album_colors": vinyl["album_colors"],
            "deleted": vinyl["deleted"],
            **play,
        }))
    def timestamp(r):
        return r.timestamp
    result.sort(key=timestamp, reverse=True)

    return result

def get_owned_vinyl(user_id, vinyl_id) -> tuple[Vinyl, DocumentReference]:
    doc_ref = db().collection(VINYLS).document(vinyl_id)
    doc = doc_ref.get()
    if doc.exists:
        vinyl = doc.to_dict() | { "id": doc.id }
        if vinyl["user_id"] != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this vinyl",
            )
        if vinyl["deleted"]:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This vinyl has been deleted",
            )

        return Vinyl.model_validate(vinyl), doc_ref
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No vinyl found by that id",
        )

@router.get("/{vinyl_id}")
@limiter.limit("50/minute")
def get_vinyl(request: Request, vinyl_id, user: VerifyUserDep) -> VinylResponse:
    vinyl, _ = get_owned_vinyl(user["uid"], vinyl_id)

    return vinyl

@router.put("/{vinyl_id}")
def update_vinyl(vinyl_id, data: VinylUpdate, user: VerifyUserDep) -> VinylResponse:
    vinyl, doc_ref = get_owned_vinyl(user["uid"], vinyl_id)
    updates = {}
    if data.album: updates["album"] = data.album
    if data.artist: updates["artist"] = data.artist
    if data.n_sides: updates["n_sides"] = data.n_sides
    if data.disc_color_hex: updates["disc_color_hex"] = data.disc_color_hex

    doc_ref.update(updates)

    return VinylResponse.model_validate(vinyl.model_dump() | updates)

class Favorite(BaseModel): favorite: bool
@router.put("/{vinyl_id}/favorite")
def update_vinyl_favorite(vinyl_id, data: Favorite, user: VerifyUserDep) -> VinylResponse:
    vinyl, doc_ref = get_owned_vinyl(user["uid"], vinyl_id)
    doc_ref.update({ "favorite": data.favorite })

    return VinylResponse.model_validate(vinyl.model_dump() | { "favorite": data.favorite })

@router.delete("/{vinyl_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_vinyl(vinyl_id, user: VerifyUserDep) -> None:
    _, doc_ref = get_owned_vinyl(user["uid"], vinyl_id)
    doc_ref.update({ "deleted": True })

@router.post("/{vinyl_id}/plays", status_code=status.HTTP_201_CREATED)
@limiter.limit("60/minute")
def play_vinyl(request: Request, vinyl_id, data: VinylPlayCreate, user: VerifyUserDep) -> VinylPlayResponse:
    vinyl, _ = get_owned_vinyl(user["uid"], vinyl_id)
    sides = data.sides if data.sides.__len__() > 0 else list(range(1, vinyl.n_sides + 1))
    timestamp = data.timestamp or SERVER_TIMESTAMP

    doc_ref = db().collection(VINYL_PLAYS).document()
    play = VinylPlay(
        user_id=user["uid"],
        vinyl_id=vinyl_id,
        sides=sides,
    )
    play_data = {
        **play.model_dump(),
        "timestamp": timestamp,
    }
    doc_ref.create(play_data)

    return VinylPlayResponse.model_validate(doc_ref.get().to_dict() | {
        "play_id": doc_ref.id,
        "album": vinyl.album,
        "artist": vinyl.artist,
        "image_url": vinyl.image_url,
        "n_sides": vinyl.n_sides,
        "album_colors": vinyl.album_colors
    })

@router.get("/{vinyl_id}/plays")
@limiter.limit("50/minute")
def get_vinyl_plays(request: Request, vinyl_id, user: VerifyUserDep) -> VinylPlaysResponse:
    vinyl, _ = get_owned_vinyl(user["uid"], vinyl_id)
    docs = (
        db().collection(VINYL_PLAYS)
        .where(filter=FieldFilter("user_id", "==", user["uid"]))
        .where(filter=FieldFilter("vinyl_id", "==", vinyl_id))
        .order_by("timestamp", direction=Query.DESCENDING)
        .limit(100)
        .stream()
    )
    plays = [{
        "play_id": doc.id,
        "sides": doc.to_dict()["sides"],
        "timestamp": doc.to_dict()["timestamp"]
    } for doc in docs]

    return VinylPlaysResponse.model_validate({
        "vinyl_id": vinyl_id,
        "album": vinyl.album,
        "artist": vinyl.artist,
        "n_sides": vinyl.n_sides,
        "image_url": vinyl.image_url,
        "plays": plays
    })

@router.delete("/{vinyl_id}/plays/{play_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_play(vinyl_id, play_id, user: VerifyUserDep) -> None:
    doc_ref = db().collection(VINYL_PLAYS).document(play_id)
    doc = doc_ref.get()
    if doc.exists:
        vinyl_play = doc.to_dict() | { "id": doc.id }
        if vinyl_play["user_id"] != user["uid"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this vinyl",
            )

        if vinyl_play["vinyl_id"] != vinyl_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vinyl Id does not match Vinyl Play",
            )

        doc_ref.delete()
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No vinyl found by that id",
        )
