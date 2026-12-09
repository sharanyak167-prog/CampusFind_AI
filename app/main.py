import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from PIL import UnidentifiedImageError
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai_engine import ai_engine
from app.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.config import settings
from app.database import Base, engine, get_db
from app.matching_service import run_matching
from app.models import ClaimVerification, ItemReport, MatchRecord, Notification, User
from app.schemas import (
    ClaimCreate,
    ClaimOut,
    ClaimReview,
    DashboardStats,
    ItemReportOut,
    MatchRecordOut,
    NotificationOut,
    TokenOut,
    UserLogin,
    UserOut,
    UserRegister,
)


STATIC_DIR = Path(__file__).resolve().parent / "static"
settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="CampusFind AI")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/uploads", StaticFiles(directory=str(settings.UPLOAD_DIR)), name="uploads")


@app.on_event("startup")
def create_database_tables() -> None:
    Base.metadata.create_all(bind=engine)


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


def _item_payload(item: ItemReport) -> dict:
    image_path = None
    if item.image_path:
        image_path = f"/uploads/{Path(item.image_path).name}"

    user = item.user
    return {
        "id": item.id,
        "user_id": item.user_id,
        "reporter_name": user.full_name if user is not None else None,
        "reporter_usn": user.usn_or_id if user is not None else None,
        "report_type": item.report_type,
        "title": item.title,
        "category": item.category,
        "description": item.description,
        "location": item.location,
        "incident_date": item.incident_date,
        "image_path": image_path,
        "verification_hint": item.verification_hint,
        "status": item.status,
        "created_at": item.created_at,
    }


def _match_payload(match: MatchRecord) -> dict:
    return {
        "id": match.id,
        "lost_item_id": match.lost_item_id,
        "found_item_id": match.found_item_id,
        "text_score": match.text_score,
        "image_score": match.image_score,
        "location_score": match.location_score,
        "date_score": match.date_score,
        "overall_score": match.overall_score,
        "status": match.status,
        "created_at": match.created_at,
        "lost_item": _item_payload(match.lost_item) if match.lost_item else None,
        "found_item": _item_payload(match.found_item) if match.found_item else None,
    }


def _claim_payload(claim: ClaimVerification) -> dict:
    claimant = claim.claimant
    return {
        "id": claim.id,
        "match_id": claim.match_id,
        "lost_item_id": claim.lost_item_id,
        "found_item_id": claim.found_item_id,
        "claimant_id": claim.claimant_id,
        "claimant_name": claimant.full_name if claimant is not None else None,
        "claimant_usn": claimant.usn_or_id if claimant is not None else None,
        "proof_description": claim.proof_description,
        "contact_info": claim.contact_info,
        "status": claim.status,
        "reviewer_notes": claim.reviewer_notes,
        "created_at": claim.created_at,
        "reviewed_at": claim.reviewed_at,
        "found_item": _item_payload(claim.found_item) if claim.found_item else None,
        "lost_item": _item_payload(claim.lost_item) if claim.lost_item else None,
    }


def _upsert_notification(
    db: Session,
    user_id: int,
    title: str,
    message: str,
    related_item_id: Optional[int],
) -> None:
    query = db.query(Notification).filter(
        Notification.user_id == user_id,
        Notification.title == title,
        Notification.related_item_id == related_item_id,
    )
    existing = query.first()
    if existing is None:
        db.add(
            Notification(
                user_id=user_id,
                title=title,
                message=message,
                related_item_id=related_item_id,
                is_read=False,
            )
        )
    else:
        existing.message = message


def _restore_item_status(db: Session, item: Optional[ItemReport]) -> None:
    if item is None or item.status != "claim_pending":
        return

    has_active_match = (
        db.query(MatchRecord.id)
        .filter(
            or_(
                MatchRecord.lost_item_id == item.id,
                MatchRecord.found_item_id == item.id,
            ),
            MatchRecord.status.in_(("suggested", "claimed", "resolved")),
        )
        .first()
        is not None
    )
    item.status = "matched" if has_active_match else "open"


MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_EXTENSIONS = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "GIF": ".gif",
    "BMP": ".bmp",
    "TIFF": ".tiff",
}


async def _save_image(upload: UploadFile) -> str:
    upload.file.seek(0, os.SEEK_END)
    size = upload.file.tell()
    upload.file.seek(0)
    if size > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Image must be 10 MB or smaller")

    try:
        with Image.open(upload.file) as image:
            image_format = image.format
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid image")
    finally:
        await upload.seek(0)

    extension = IMAGE_EXTENSIONS.get(image_format or "")
    if extension is None:
        raise HTTPException(status_code=400, detail="Unsupported image format")

    filename = f"{uuid.uuid4().hex}{extension}"
    destination = settings.UPLOAD_DIR / filename
    try:
        with destination.open("wb") as target:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                target.write(chunk)
    except Exception:
        try:
            destination.unlink()
        except FileNotFoundError:
            pass
        raise
    finally:
        await upload.close()
    return filename


@app.post(
    "/api/auth/register",
    response_model=TokenOut,
    status_code=status.HTTP_201_CREATED,
)
def register(payload: UserRegister, db: Session = Depends(get_db)) -> TokenOut:
    if payload.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator accounts cannot be self-registered",
        )

    email = str(payload.email).lower()
    existing = (
        db.query(User)
        .filter(or_(func.lower(User.email) == email, User.usn_or_id == payload.usn_or_id))
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Email or user ID is already registered")

    user = User(
        full_name=payload.full_name,
        usn_or_id=payload.usn_or_id,
        email=email,
        role=payload.role,
        department=payload.department,
        phone=payload.phone,
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    try:
        db.commit()
        db.refresh(user)
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or user ID is already registered")
    except Exception:
        db.rollback()
        raise

    token = create_access_token({"sub": str(user.id)})
    return TokenOut(
        access_token=token,
        user=UserOut.model_validate(user),
    )


@app.post("/api/auth/login", response_model=TokenOut)
def login(payload: UserLogin, db: Session = Depends(get_db)) -> TokenOut:
    identifier = payload.identifier.strip()
    user = (
        db.query(User)
        .filter(
            or_(
                func.lower(User.email) == identifier.lower(),
                func.lower(User.usn_or_id) == identifier.lower(),
            )
        )
        .first()
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid identifier or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token({"sub": str(user.id)})
    return TokenOut(
        access_token=token,
        user=UserOut.model_validate(user),
    )


@app.get("/api/auth/me", response_model=UserOut)
def read_current_user(
    current_user: User = Depends(get_current_user),
) -> UserOut:
    return UserOut.model_validate(current_user)


@app.get("/api/stats", response_model=DashboardStats)
def read_dashboard_stats(db: Session = Depends(get_db)) -> DashboardStats:
    return DashboardStats(
        total_lost=db.query(ItemReport).filter(ItemReport.report_type == "lost").count(),
        total_found=db.query(ItemReport).filter(ItemReport.report_type == "found").count(),
        total_matches=db.query(MatchRecord).count(),
        pending_claims=(
            db.query(ClaimVerification)
            .filter(ClaimVerification.status == "pending")
            .count()
        ),
        resolved_items=(
            db.query(ItemReport)
            .filter(ItemReport.status == "resolved")
            .count()
        ),
        ai_mode=ai_engine.get_mode_summary(),
    )


@app.get("/api/reports", response_model=List[ItemReportOut])
def list_reports(
    search: Optional[str] = Query(default=None, max_length=200),
    report_type: Optional[str] = Query(default=None, pattern="^(lost|found)$"),
    category: Optional[str] = Query(default=None, max_length=60),
    report_status: Optional[str] = Query(
        default=None,
        alias="status",
        pattern="^(open|matched|claim_pending|resolved)$",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[ItemReportOut]:
    query = db.query(ItemReport)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                ItemReport.title.ilike(term),
                ItemReport.description.ilike(term),
                ItemReport.location.ilike(term),
            )
        )
    if report_type is not None:
        query = query.filter(ItemReport.report_type == report_type)
    if category is not None:
        query = query.filter(ItemReport.category == category)
    if report_status is not None:
        query = query.filter(ItemReport.status == report_status)

    reports = query.order_by(ItemReport.created_at.desc()).all()
    return [ItemReportOut.model_validate(_item_payload(report)) for report in reports]


@app.post("/api/reports", status_code=status.HTTP_201_CREATED)
async def create_report(
    report_type: str = Form(..., pattern="^(lost|found)$"),
    title: str = Form(..., min_length=1, max_length=160),
    category: str = Form(..., min_length=1, max_length=60),
    description: str = Form(..., min_length=1),
    location: str = Form(..., min_length=1, max_length=120),
    incident_date: datetime = Form(...),
    verification_hint: Optional[str] = Form(default=None, max_length=255),
    image: Optional[UploadFile] = File(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    image_filename = None
    report = None
    try:
        if image is not None and image.filename:
            image_filename = await _save_image(image)

        report = ItemReport(
            user_id=current_user.id,
            report_type=report_type,
            title=title,
            category=category,
            description=description,
            location=location,
            incident_date=incident_date,
            image_path=image_filename,
            verification_hint=verification_hint,
        )
        db.add(report)
        db.flush()
        matches = run_matching(db, report)
        return {
            "report": ItemReportOut.model_validate(_item_payload(report)),
            "matches": [
                MatchRecordOut.model_validate(_match_payload(match))
                for match in matches
            ],
        }
    except HTTPException:
        db.rollback()
        if image_filename is not None and report is None:
            _remove_saved_image(image_filename)
        raise
    except Exception:
        db.rollback()
        if image_filename is not None:
            saved_report = (
                db.query(ItemReport)
                .filter(ItemReport.image_path == image_filename)
                .first()
            )
            if saved_report is None:
                _remove_saved_image(image_filename)
        raise
    finally:
        if image is not None:
            await image.close()


def _remove_saved_image(filename: str) -> None:
    try:
        (settings.UPLOAD_DIR / filename).unlink()
    except FileNotFoundError:
        pass


@app.get("/api/matches", response_model=List[MatchRecordOut])
def list_matches(
    report_id: Optional[int] = Query(default=None, gt=0),
    mine: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[MatchRecordOut]:
    query = db.query(MatchRecord).filter(
        MatchRecord.status.in_(("suggested", "claimed", "resolved"))
    )
    if report_id is not None:
        if db.query(ItemReport.id).filter(ItemReport.id == report_id).first() is None:
            raise HTTPException(status_code=404, detail="Report not found")
        query = query.filter(
            or_(
                MatchRecord.lost_item_id == report_id,
                MatchRecord.found_item_id == report_id,
            )
        )
    if mine:
        query = query.filter(
            or_(
                MatchRecord.lost_item.has(ItemReport.user_id == current_user.id),
                MatchRecord.found_item.has(ItemReport.user_id == current_user.id),
            )
        )

    matches = query.order_by(MatchRecord.overall_score.desc()).all()
    return [MatchRecordOut.model_validate(_match_payload(match)) for match in matches]


@app.post(
    "/api/claims",
    response_model=ClaimOut,
    status_code=status.HTTP_201_CREATED,
)
def create_claim(
    payload: ClaimCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimOut:
    found_item = db.query(ItemReport).filter(ItemReport.id == payload.found_item_id).first()
    if found_item is None:
        raise HTTPException(status_code=404, detail="Found item not found")
    if found_item.report_type != "found":
        raise HTTPException(status_code=400, detail="Claims must reference a found item")
    if found_item.user_id == current_user.id:
        raise HTTPException(status_code=403, detail="You cannot claim an item you reported")
    if found_item.status == "resolved":
        raise HTTPException(status_code=409, detail="This item has already been resolved")

    pending_claim = (
        db.query(ClaimVerification.id)
        .filter(
            ClaimVerification.found_item_id == found_item.id,
            ClaimVerification.status == "pending",
        )
        .first()
    )
    if pending_claim is not None:
        raise HTTPException(
            status_code=409,
            detail="A pending claim already exists for this found item",
        )

    lost_item = None
    if payload.lost_item_id is not None:
        lost_item = db.query(ItemReport).filter(ItemReport.id == payload.lost_item_id).first()
        if lost_item is None:
            raise HTTPException(status_code=404, detail="Lost item not found")
        if lost_item.report_type != "lost":
            raise HTTPException(status_code=400, detail="Claim reference must be a lost item")
        if lost_item.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="You may only claim with your own lost report")

    match = None
    if payload.match_id is not None:
        match = db.query(MatchRecord).filter(MatchRecord.id == payload.match_id).first()
        if match is None:
            raise HTTPException(status_code=404, detail="Match not found")
        if match.found_item_id != found_item.id:
            raise HTTPException(status_code=400, detail="Match does not reference this found item")
        if lost_item is not None and match.lost_item_id != lost_item.id:
            raise HTTPException(status_code=400, detail="Match does not reference this lost item")
        if match.status != "suggested":
            raise HTTPException(status_code=409, detail="This match is not available for a claim")
        if lost_item is None:
            lost_item = match.lost_item
        if lost_item.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="You may only claim your own lost item")

    claim = ClaimVerification(
        match_id=match.id if match is not None else None,
        lost_item_id=lost_item.id if lost_item is not None else None,
        found_item_id=found_item.id,
        claimant_id=current_user.id,
        proof_description=payload.proof_description,
        contact_info=payload.contact_info,
    )
    db.add(claim)
    if found_item.status in ("open", "matched"):
        found_item.status = "claim_pending"
    if lost_item is not None and lost_item.status in ("open", "matched"):
        lost_item.status = "claim_pending"
    if match is not None:
        match.status = "claimed"

    _upsert_notification(
        db=db,
        user_id=found_item.user_id,
        title="Ownership claim submitted",
        message=f"A user submitted an ownership claim for '{found_item.title}'.",
        related_item_id=found_item.id,
    )
    try:
        db.commit()
        db.refresh(claim)
    except Exception:
        db.rollback()
        raise
    return ClaimOut.model_validate(_claim_payload(claim))


@app.get("/api/claims", response_model=List[ClaimOut])
def list_claims(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[ClaimOut]:
    query = db.query(ClaimVerification)
    if current_user.role != "admin":
        query = query.join(
            ItemReport,
            ClaimVerification.found_item_id == ItemReport.id,
        ).filter(
            or_(
                ClaimVerification.claimant_id == current_user.id,
                ItemReport.user_id == current_user.id,
            )
        )
    claims = query.order_by(ClaimVerification.created_at.desc()).all()
    return [ClaimOut.model_validate(_claim_payload(claim)) for claim in claims]


@app.patch("/api/claims/{claim_id}/review", response_model=ClaimOut)
def review_claim(
    claim_id: int,
    payload: ClaimReview,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ClaimOut:
    claim = (
        db.query(ClaimVerification)
        .filter(ClaimVerification.id == claim_id)
        .first()
    )
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    if claim.claimant_id == current_user.id:
        raise HTTPException(status_code=403, detail="You cannot review your own claim")

    found_item = claim.found_item
    if current_user.role != "admin" and found_item.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="You are not allowed to review this claim")
    if claim.status != "pending":
        raise HTTPException(status_code=409, detail="This claim has already been reviewed")

    match = None
    if claim.match_id is not None:
        match = db.query(MatchRecord).filter(MatchRecord.id == claim.match_id).first()
    elif claim.lost_item_id is not None:
        match = (
            db.query(MatchRecord)
            .filter(
                MatchRecord.lost_item_id == claim.lost_item_id,
                MatchRecord.found_item_id == claim.found_item_id,
            )
            .first()
        )

    claim.status = payload.status
    claim.reviewer_notes = payload.reviewer_notes
    claim.reviewed_at = datetime.now(timezone.utc)

    if payload.status == "approved":
        found_item.status = "resolved"
        if claim.lost_item is not None:
            claim.lost_item.status = "resolved"
        if match is not None:
            match.status = "resolved"
        notification_message = f"Your claim for '{found_item.title}' was approved."
    else:
        _restore_item_status(db, found_item)
        _restore_item_status(db, claim.lost_item)
        if match is not None and match.status == "claimed":
            match.status = "suggested"
        notification_message = f"Your claim for '{found_item.title}' was rejected."

    _upsert_notification(
        db=db,
        user_id=claim.claimant_id,
        title="Ownership claim reviewed",
        message=notification_message,
        related_item_id=found_item.id,
    )

    try:
        db.commit()
        db.refresh(claim)
    except Exception:
        db.rollback()
        raise
    return ClaimOut.model_validate(_claim_payload(claim))


@app.get("/api/notifications", response_model=List[NotificationOut])
def list_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[NotificationOut]:
    notifications = (
        db.query(Notification)
        .filter(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc())
        .all()
    )
    return [NotificationOut.model_validate(notification) for notification in notifications]


@app.patch(
    "/api/notifications/{notification_id}/read",
    response_model=NotificationOut,
)
def mark_notification_read(
    notification_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> NotificationOut:
    notification = (
        db.query(Notification)
        .filter(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
        .first()
    )
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")

    notification.is_read = True
    try:
        db.commit()
        db.refresh(notification)
    except Exception:
        db.rollback()
        raise
    return NotificationOut.model_validate(notification)
