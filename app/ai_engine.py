import hashlib
import logging
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

from app.config import settings

logger = logging.getLogger(__name__)

# Campus zone groupings for location-based matching
CAMPUS_ZONES: Dict[str, List[str]] = {
    "academic_main": [
        "main block", "academic block", "cs department", "cse", "ise", "ece",
        "aiml", "csbs", "classroom", "lecture hall", "seminar hall", "lab", "computer lab",
    ],
    "library_study": [
        "library", "central library", "reading room", "digital library", "study hall",
    ],
    "food_social": [
        "canteen", "cafeteria", "food court", "mess", "student center", "quad", "courtyard",
    ],
    "sports_outdoor": [
        "ground", "sports complex", "basketball court", "auditorium", "parking", "main gate", "bus bay",
    ],
    "admin_hostel": [
        "admin block", "office", "reception", "hostel", "boys hostel", "girls hostel",
    ],
}


def cosine_similarity(vec_a: Optional[List[float]], vec_b: Optional[List[float]]) -> float:
    """Compute cosine similarity clamped to [0.0, 1.0]."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    norm_a = float(np.linalg.norm(a))
    norm_b = float(np.linalg.norm(b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    sim = float(np.dot(a, b) / (norm_a * norm_b))
    return max(0.0, min(1.0, sim))


class AIEngine:
    """
    Hybrid AI Matching Engine for CampusFind AI:
    - NLP: Sentence Transformers (all-MiniLM-L6-v2) with hashed n-gram fallback
    - Vision: Pretrained CLIP (openai/clip-vit-base-patch32) with color/spatial histogram fallback
    - Similarity: Cosine Similarity + Campus Location & Date Proximity
    """

    def __init__(self):
        self._nlp_model = None
        self._clip_model = None
        self._clip_processor = None
        self._nlp_attempted = False
        self._clip_attempted = False
        self.nlp_backend = "lightweight-semantic-fallback"
        self.clip_backend = "lightweight-visual-fallback"

    def _load_nlp_model(self):
        if self._nlp_attempted:
            return
        self._nlp_attempted = True
        if not settings.ENABLE_TRANSFORMER_MODELS:
            return
        try:
            from sentence_transformers import SentenceTransformer

            self._nlp_model = SentenceTransformer(settings.NLP_MODEL_NAME)
            self.nlp_backend = f"sentence-transformers:{settings.NLP_MODEL_NAME}"
            logger.info("Loaded NLP model: %s", self.nlp_backend)
        except Exception as exc:
            logger.warning("SentenceTransformer unavailable (%s); using fallback.", exc)
            self._nlp_model = None

    def _load_clip_model(self):
        if self._clip_attempted:
            return
        self._clip_attempted = True
        if not settings.ENABLE_TRANSFORMER_MODELS:
            return
        try:
            from transformers import CLIPModel, CLIPProcessor

            self._clip_processor = CLIPProcessor.from_pretrained(settings.CLIP_MODEL_NAME)
            self._clip_model = CLIPModel.from_pretrained(settings.CLIP_MODEL_NAME)
            self._clip_model.eval()
            self.clip_backend = f"clip:{settings.CLIP_MODEL_NAME}"
            logger.info("Loaded CLIP model: %s", self.clip_backend)
        except Exception as exc:
            logger.warning("CLIP model unavailable (%s); using fallback.", exc)
            self._clip_model = None
            self._clip_processor = None

    def get_mode_summary(self) -> str:
        if self._nlp_model is not None and self._clip_model is not None:
            return "SentenceTransformer + CLIP"
        if self._nlp_model is not None:
            return "SentenceTransformer + Visual Fallback"
        if self._clip_model is not None:
            return "Semantic Fallback + CLIP"
        return "Hybrid Semantic & Visual (Lightweight)"

    @staticmethod
    def _fallback_text_embedding(text: str, dim: int = 256) -> List[float]:
        """Deterministic hashed word + character 3-gram embedding."""
        vec = np.zeros(dim, dtype=np.float32)
        cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
        tokens = [t for t in cleaned.split() if len(t) > 1]
        for tok in tokens:
            h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
            vec[h % dim] += 2.0
            if len(tok) >= 3:
                for i in range(len(tok) - 2):
                    gram = tok[i : i + 3]
                    hg = int(hashlib.md5(gram.encode("utf-8")).hexdigest(), 16)
                    vec[hg % dim] += 0.5
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec.tolist()

    @staticmethod
    def _fallback_image_embedding(image_path: Path) -> List[float]:
        """Fast RGB + spatial grid color histogram vector (84 dims)."""
        with Image.open(image_path) as img:
            rgb = img.convert("RGB").resize((64, 64))
            arr = np.asarray(rgb, dtype=np.float32) / 255.0

        features: List[float] = []
        # Global 16-bin histogram per channel (48 dims)
        for ch in range(3):
            hist, _ = np.histogram(arr[:, :, ch], bins=16, range=(0.0, 1.0))
            features.extend(hist.astype(np.float32).tolist())

        # 2x2 spatial grid mean & std RGB (24 dims)
        for r_slice in (slice(0, 32), slice(32, 64)):
            for c_slice in (slice(0, 32), slice(32, 64)):
                patch = arr[r_slice, c_slice]
                features.extend(patch.mean(axis=(0, 1)).tolist())
                features.extend(patch.std(axis=(0, 1)).tolist())

        vec = np.asarray(features, dtype=np.float32)
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec.tolist()

    def encode_text(self, title: str, category: str, description: str) -> List[float]:
        combined = f"{category}. {title}. {description}".strip()
        self._load_nlp_model()
        if self._nlp_model is not None:
            emb = self._nlp_model.encode(combined, normalize_embeddings=True)
            return emb.tolist()
        return self._fallback_text_embedding(combined)

    def encode_image(self, image_path: Optional[str]) -> Optional[List[float]]:
        if not image_path:
            return None
        path = Path(image_path)
        if not path.is_absolute():
            path = settings.UPLOAD_DIR / path.name
        if not path.exists():
            return None

        self._load_clip_model()
        if self._clip_model is not None and self._clip_processor is not None:
            try:
                import torch

                with Image.open(path) as img:
                    rgb = img.convert("RGB")
                    inputs = self._clip_processor(images=rgb, return_tensors="pt")
                with torch.no_grad():
                    feats = self._clip_model.get_image_features(**inputs)
                    feats = feats / feats.norm(p=2, dim=-1, keepdim=True)
                return feats[0].cpu().numpy().tolist()
            except Exception as exc:
                logger.warning("CLIP inference failed (%s); using fallback.", exc)

        return self._fallback_image_embedding(path)

    @staticmethod
    def compute_location_score(loc_a: str, loc_b: str) -> float:
        a = loc_a.strip().lower()
        b = loc_b.strip().lower()
        if not a or not b:
            return 0.0
        if a == b:
            return 1.0
        if a in b or b in a:
            return 0.85

        tokens_a = set(re.findall(r"[a-z0-9]+", a))
        tokens_b = set(re.findall(r"[a-z0-9]+", b))
        if tokens_a and tokens_b:
            jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
            if jaccard >= 0.4:
                return round(0.55 + 0.4 * jaccard, 4)

        zone_a = AIEngine._find_zone(a)
        zone_b = AIEngine._find_zone(b)
        if zone_a and zone_b and zone_a == zone_b:
            return 0.65

        return 0.15

    @staticmethod
    def _find_zone(location_lower: str) -> Optional[str]:
        for zone, keywords in CAMPUS_ZONES.items():
            if any(kw in location_lower for kw in keywords):
                return zone
        return None

    @staticmethod
    def compute_date_score(lost_date: datetime, found_date: datetime) -> float:
        # Normalize naive/aware datetimes
        if lost_date.tzinfo is None:
            lost_date = lost_date.replace(tzinfo=timezone.utc)
        if found_date.tzinfo is None:
            found_date = found_date.replace(tzinfo=timezone.utc)

        diff_hours = abs((found_date - lost_date).total_seconds()) / 3600.0
        # Penalize slightly if found is more than 24h before lost (could be user estimation error)
        if (found_date - lost_date).total_seconds() < -86400:
            diff_hours *= 1.5

        # Exponential decay: ~1.0 same day, ~0.78 after 2 days, ~0.48 after 7 days
        score = math.exp(-diff_hours / 240.0)
        return round(max(0.0, min(1.0, score)), 4)

    def score_pair(
        self,
        lost_category: str,
        lost_text_emb: Optional[List[float]],
        lost_img_emb: Optional[List[float]],
        lost_location: str,
        lost_date: datetime,
        found_category: str,
        found_text_emb: Optional[List[float]],
        found_img_emb: Optional[List[float]],
        found_location: str,
        found_date: datetime,
    ) -> Tuple[float, float, float, float, float]:
        text_score = cosine_similarity(lost_text_emb, found_text_emb)
        # Category boost/alignment
        if lost_category.strip().lower() == found_category.strip().lower():
            text_score = min(1.0, text_score * 0.85 + 0.15)

        has_both_images = bool(lost_img_emb and found_img_emb)
        image_score = cosine_similarity(lost_img_emb, found_img_emb) if has_both_images else 0.0
        location_score = self.compute_location_score(lost_location, found_location)
        date_score = self.compute_date_score(lost_date, found_date)

        if has_both_images:
            overall = (
                0.40 * text_score
                + 0.35 * image_score
                + 0.15 * location_score
                + 0.10 * date_score
            )
        else:
            overall = (
                0.62 * text_score
                + 0.23 * location_score
                + 0.15 * date_score
            )

        return (
            round(text_score, 4),
            round(image_score, 4),
            round(location_score, 4),
            round(date_score, 4),
            round(overall, 4),
        )


ai_engine = AIEngine()
