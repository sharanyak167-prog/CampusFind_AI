import math
from typing import List, Optional

from PIL import Image
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai_engine import ai_engine
from app.config import settings
from app.models import ItemReport, MatchRecord, Notification


def _valid_embedding(value: Optional[object]) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(
            isinstance(component, (int, float))
            and math.isfinite(component)
            for component in value
        )
    )


def ensure_report_embeddings(db: Session, report: ItemReport) -> ItemReport:
    """Generate and persist missing text/image embeddings for a report."""
    changed = False

    if not _valid_embedding(report.text_embedding):
        report.text_embedding = ai_engine.encode_text(
            report.title,
            report.category,
            report.description,
        )
        changed = True

    if not _valid_embedding(report.image_embedding):
        if report.image_embedding is not None:
            report.image_embedding = None
            changed = True
    if report.image_embedding is None and report.image_path:
        try:
            image_embedding = ai_engine.encode_image(report.image_path)
            if _valid_embedding(image_embedding):
                report.image_embedding = image_embedding
                changed = True
        except (OSError, ValueError, Image.DecompressionBombError):
            # Image decoding/model failures must not block text-only matching.
            if report.image_embedding is not None:
                changed = True
            report.image_embedding = None

    if changed:
        db.flush()
    return report


def _create_notification(
    db: Session,
    user_id: int,
    title: str,
    message: str,
    related_item_id: int,
    create_if_missing: bool = True,
) -> None:
    existing = (
        db.query(Notification)
        .filter(
            Notification.user_id == user_id,
            Notification.title == title,
            Notification.related_item_id == related_item_id,
        )
        .first()
    )
    if existing is None and create_if_missing:
        db.add(
            Notification(
                user_id=user_id,
                title=title,
                message=message,
                related_item_id=related_item_id,
                is_read=False,
            )
        )
    elif existing is not None and existing.message != message:
        existing.message = message


def _notify_match(db: Session, lost_item: ItemReport, found_item: ItemReport, overall_score: float) -> None:
    title = "Potential match identified"
    percentage = round(overall_score * 100)

    _create_notification(
        db=db,
        user_id=lost_item.user_id,
        title=title,
        message=(
            f"A found item matching your lost item '{lost_item.title}' was identified "
            f"with a {percentage}% overall score ({overall_score:.4f})."
        ),
        related_item_id=found_item.id,
    )
    _create_notification(
        db=db,
        user_id=found_item.user_id,
        title=title,
        message=(
            f"Your found item '{found_item.title}' may match a lost item "
            f"with a {percentage}% overall score ({overall_score:.4f})."
        ),
        related_item_id=lost_item.id,
    )


def score_and_save_match(
    db: Session,
    lost_item: ItemReport,
    found_item: ItemReport,
) -> Optional[MatchRecord]:
    """Score one opposite-type item pair and create or update its match record."""
    if lost_item.report_type != "lost" or found_item.report_type != "found":
        return None
    if lost_item.id is None or found_item.id is None:
        return None

    ensure_report_embeddings(db, lost_item)
    ensure_report_embeddings(db, found_item)

    text_score, image_score, location_score, date_score, overall_score = ai_engine.score_pair(
        lost_category=lost_item.category,
        lost_text_emb=lost_item.text_embedding,
        lost_img_emb=lost_item.image_embedding,
        lost_location=lost_item.location,
        lost_date=lost_item.incident_date,
        found_category=found_item.category,
        found_text_emb=found_item.text_embedding,
        found_img_emb=found_item.image_embedding,
        found_location=found_item.location,
        found_date=found_item.incident_date,
    )

    match = (
        db.query(MatchRecord)
        .filter(
            MatchRecord.lost_item_id == lost_item.id,
            MatchRecord.found_item_id == found_item.id,
        )
        .first()
    )

    if overall_score < settings.MIN_MATCH_THRESHOLD:
        if match is not None and match.status == "suggested":
            match.text_score = text_score
            match.image_score = image_score
            match.location_score = location_score
            match.date_score = date_score
            match.overall_score = overall_score
            match.status = "dismissed"
            title = "Potential match identified"
            percentage = round(overall_score * 100)
            _create_notification(
                db=db,
                user_id=lost_item.user_id,
                title=title,
                message=(
                    f"The potential match for your lost item '{lost_item.title}' "
                    f"no longer meets the match threshold (updated score: "
                    f"{percentage}%, {overall_score:.4f})."
                ),
                related_item_id=found_item.id,
                create_if_missing=False,
            )
            _create_notification(
                db=db,
                user_id=found_item.user_id,
                title=title,
                message=(
                    f"The potential match for your found item '{found_item.title}' "
                    f"no longer meets the match threshold (updated score: "
                    f"{percentage}%, {overall_score:.4f})."
                ),
                related_item_id=lost_item.id,
                create_if_missing=False,
            )
        return None

    if match is None:
        db.flush()
        try:
            with db.begin_nested():
                match = MatchRecord(
                    lost_item_id=lost_item.id,
                    found_item_id=found_item.id,
                )
                db.add(match)
                db.flush()
        except IntegrityError:
            match = (
                db.query(MatchRecord)
                .filter(
                    MatchRecord.lost_item_id == lost_item.id,
                    MatchRecord.found_item_id == found_item.id,
                )
                .first()
            )
            if match is None:
                raise

    match.text_score = text_score
    match.image_score = image_score
    match.location_score = location_score
    match.date_score = date_score
    match.overall_score = overall_score
    if match.status == "dismissed":
        match.status = "suggested"
    elif match.status != "suggested":
        return None

    if lost_item.status == "open":
        lost_item.status = "matched"
    if found_item.status == "open":
        found_item.status = "matched"
    _notify_match(db, lost_item, found_item, overall_score)
    return match


def find_matches_for_report(db: Session, report: ItemReport) -> List[MatchRecord]:
    """Find, score, and rank matches for one lost or found report."""
    if report.status not in ("open", "matched"):
        return []

    if report.report_type == "lost":
        candidates = (
            db.query(ItemReport)
            .filter(
                ItemReport.report_type == "found",
                ItemReport.status.in_(("open", "matched")),
                ItemReport.id != report.id,
            )
            .all()
        )
        matches = [
            score_and_save_match(db, report, found_item)
            for found_item in candidates
        ]
    elif report.report_type == "found":
        candidates = (
            db.query(ItemReport)
            .filter(
                ItemReport.report_type == "lost",
                ItemReport.status.in_(("open", "matched")),
                ItemReport.id != report.id,
            )
            .all()
        )
        matches = [
            score_and_save_match(db, lost_item, report)
            for lost_item in candidates
        ]
    else:
        matches = []

    saved_matches = [match for match in matches if match is not None]
    return sorted(saved_matches, key=lambda match: match.overall_score, reverse=True)


def run_matching(db: Session, report: ItemReport) -> List[MatchRecord]:
    """
    Discover and persist matches for a report, then return ranked matches.

    This is the main entry point for app/main.py.
    """
    try:
        matches = find_matches_for_report(db, report)
        db.commit()
        for match in matches:
            db.refresh(match)
        return matches
    except IntegrityError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
