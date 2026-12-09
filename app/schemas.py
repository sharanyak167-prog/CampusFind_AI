from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, EmailStr, Field


class UserRegister(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    usn_or_id: str = Field(..., min_length=3, max_length=40)
    email: EmailStr
    role: str = Field(default="student", pattern="^(student|faculty|admin)$")
    department: Optional[str] = Field(default=None, max_length=80)
    phone: Optional[str] = Field(default=None, max_length=20)
    password: str = Field(..., min_length=6, max_length=128)


class UserLogin(BaseModel):
    identifier: str  # email or USN/ID
    password: str


class UserOut(BaseModel):
    id: int
    full_name: str
    usn_or_id: str
    email: str
    role: str
    department: Optional[str] = None
    phone: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ItemReportOut(BaseModel):
    id: int
    user_id: int
    reporter_name: Optional[str] = None
    reporter_usn: Optional[str] = None
    report_type: str
    title: str
    category: str
    description: str
    location: str
    incident_date: datetime
    image_path: Optional[str] = None
    verification_hint: Optional[str] = None
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class MatchRecordOut(BaseModel):
    id: int
    lost_item_id: int
    found_item_id: int
    text_score: float
    image_score: float
    location_score: float
    date_score: float
    overall_score: float
    status: str
    created_at: datetime
    lost_item: Optional[ItemReportOut] = None
    found_item: Optional[ItemReportOut] = None

    model_config = {"from_attributes": True}


class ClaimCreate(BaseModel):
    match_id: Optional[int] = None
    lost_item_id: Optional[int] = None
    found_item_id: int
    proof_description: str = Field(..., min_length=5, max_length=1000)
    contact_info: Optional[str] = Field(default=None, max_length=120)


class ClaimReview(BaseModel):
    status: str = Field(..., pattern="^(approved|rejected)$")
    reviewer_notes: Optional[str] = Field(default=None, max_length=500)


class ClaimOut(BaseModel):
    id: int
    match_id: Optional[int] = None
    lost_item_id: Optional[int] = None
    found_item_id: int
    claimant_id: int
    claimant_name: Optional[str] = None
    claimant_usn: Optional[str] = None
    proof_description: str
    contact_info: Optional[str] = None
    status: str
    reviewer_notes: Optional[str] = None
    created_at: datetime
    reviewed_at: Optional[datetime] = None
    found_item: Optional[ItemReportOut] = None
    lost_item: Optional[ItemReportOut] = None

    model_config = {"from_attributes": True}


class NotificationOut(BaseModel):
    id: int
    user_id: int
    title: str
    message: str
    related_item_id: Optional[int] = None
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class DashboardStats(BaseModel):
    total_lost: int
    total_found: int
    total_matches: int
    pending_claims: int
    resolved_items: int
    ai_mode: str
