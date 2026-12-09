import asyncio
import io
import os
from datetime import datetime, timezone

import httpx
import pytest
from PIL import Image

# Use isolated test DB and fast deterministic fallback embeddings in unit tests
os.environ["DATABASE_URL"] = "sqlite:///./test_campusfind_ai.db"
os.environ["CAMPUSFIND_SKIP_SEED"] = "1"
os.environ["ENABLE_TRANSFORMER_MODELS"] = "false"

from app.database import Base, engine
from app.main import app


@pytest.fixture(autouse=True)
def setup_clean_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


def _make_test_image(color=(30, 80, 200)) -> bytes:
    img = Image.new("RGB", (64, 64), color=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_full_lost_match_claim_recovery_workflow():
    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Register Owner (Sharanya) and Finder (Emad)
            r1 = await client.post(
                "/api/auth/register",
                json={
                    "full_name": "Sharanya K",
                    "usn_or_id": "4SO24CB050",
                    "email": "sharanya@campus.edu",
                    "role": "student",
                    "department": "CSBS",
                    "password": "password123",
                },
            )
            assert r1.status_code == 201, r1.text
            owner_token = r1.json()["access_token"]

            r2 = await client.post(
                "/api/auth/register",
                json={
                    "full_name": "Sheik Emad Hussain",
                    "usn_or_id": "4SO24CB051",
                    "email": "emad@campus.edu",
                    "role": "student",
                    "department": "CSBS",
                    "password": "password123",
                },
            )
            assert r2.status_code == 201, r2.text
            finder_token = r2.json()["access_token"]

            now_iso = datetime.now(timezone.utc).isoformat()
            img_bytes = _make_test_image((25, 75, 190))

            # 2. Owner reports Lost item with photo
            lost_res = await client.post(
                "/api/reports",
                headers={"Authorization": f"Bearer {owner_token}"},
                data={
                    "report_type": "lost",
                    "title": "Blue Milton Water Bottle",
                    "category": "Water Bottle",
                    "description": "Navy blue Milton steel water bottle with CSBS sticker",
                    "location": "Central Library",
                    "incident_date": now_iso,
                    "verification_hint": "Has CSBS sticker at the bottom",
                },
                files={"image": ("bottle.png", img_bytes, "image/png")},
            )
            assert lost_res.status_code == 201, lost_res.text
            lost_id = lost_res.json()["report"]["id"]

            # 3. Finder reports Found item with similar description, photo, and same location
            found_res = await client.post(
                "/api/reports",
                headers={"Authorization": f"Bearer {finder_token}"},
                data={
                    "report_type": "found",
                    "title": "Blue Steel Insulated Bottle",
                    "category": "Water Bottle",
                    "description": "Found a navy blue Milton steel bottle on library reading table",
                    "location": "Central Library",
                    "incident_date": now_iso,
                },
                files={"image": ("found_bottle.png", img_bytes, "image/png")},
            )
            assert found_res.status_code == 201, found_res.text
            found_data = found_res.json()
            found_id = found_data["report"]["id"]
            matches = found_data["matches"]

            assert len(matches) >= 1
            top_match = matches[0]
            assert top_match["lost_item_id"] == lost_id
            assert top_match["found_item_id"] == found_id
            assert top_match["overall_score"] >= 0.70
            assert top_match["image_score"] > 0.90
            assert top_match["location_score"] == 1.0

            # 4. Owner initiates ownership claim
            claim_res = await client.post(
                "/api/claims",
                headers={"Authorization": f"Bearer {owner_token}"},
                json={
                    "match_id": top_match["id"],
                    "lost_item_id": lost_id,
                    "found_item_id": found_id,
                    "proof_description": "It has a CSBS sticker on the bottom and a tiny dent.",
                    "contact_info": "9876543210",
                },
            )
            assert claim_res.status_code == 201, claim_res.text
            claim_id = claim_res.json()["id"]

            # 5. Finder approves ownership verification -> marks items as resolved
            review_res = await client.patch(
                f"/api/claims/{claim_id}/review",
                headers={"Authorization": f"Bearer {finder_token}"},
                json={"status": "approved", "reviewer_notes": "Verified sticker, handed over."},
            )
            assert review_res.status_code == 200, review_res.text
            assert review_res.json()["status"] == "approved"

            # 6. Verify both reports are now resolved and stats reflect recovery
            stats = (await client.get("/api/stats")).json()
            assert stats["resolved_items"] == 2
            assert stats["total_lost"] == 1
            assert stats["total_found"] == 1

            # 7. Verify notifications were created for owner
            notifs = (
                await client.get(
                    "/api/notifications",
                    headers={"Authorization": f"Bearer {owner_token}"},
                )
            ).json()
            assert len(notifs) >= 1

    asyncio.run(_run())
