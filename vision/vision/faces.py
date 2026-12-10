"""Reconnaissance faciale locale avec OpenCV (YuNet pour détecter, SFace pour reconnaître).

Léger (quelques Mo de modèles), rapide sur un processeur, et rien ne quitte le PC.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("nelly.vision.faces")

MIN_FACE_PX = 48  # en dessous, le visage est trop petit pour être reconnu de façon fiable
MAX_WIDTH = 1280


@dataclass
class FaceResult:
    user_id: str | None
    score: float
    box: tuple[int, int, int, int]


class FaceEngine:
    def __init__(self, models_dir: Path, faces_dir: Path, threshold: float = 0.40) -> None:
        self.faces_dir = faces_dir
        self.threshold = threshold
        self.detector = cv2.FaceDetectorYN.create(
            str(models_dir / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.8, 0.3, 5000
        )
        self.recognizer = cv2.FaceRecognizerSF.create(str(models_dir / "face_recognition_sface_2021dec.onnx"), "")
        self.known: dict[str, list[np.ndarray]] = {}
        self.status: dict[str, dict[str, int]] = {}
        self._signature: tuple = ()

    # ------------------------------------------------------------ helpers
    @staticmethod
    def decode(jpeg: bytes) -> np.ndarray | None:
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return None
        h, w = img.shape[:2]
        if w > MAX_WIDTH:
            img = cv2.resize(img, (MAX_WIDTH, int(h * MAX_WIDTH / w)))
        return img

    def detect(self, img: np.ndarray) -> np.ndarray:
        h, w = img.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(img)
        return faces if faces is not None else np.empty((0, 15), dtype=np.float32)

    def feature(self, img: np.ndarray, face: np.ndarray) -> np.ndarray:
        aligned = self.recognizer.alignCrop(img, face)
        return self.recognizer.feature(aligned)

    # ----------------------------------------------------------- enrolment
    def reload_if_changed(self, user_ids: list[str]) -> None:
        files = []
        for uid in user_ids:
            folder = self.faces_dir / uid
            if folder.is_dir():
                files += [(uid, p.name, p.stat().st_mtime) for p in sorted(folder.glob("*.jpg"))]
        signature = tuple(files)
        if signature == self._signature:
            return
        self._signature = signature
        known: dict[str, list[np.ndarray]] = {}
        status: dict[str, dict[str, int]] = {}
        for uid in user_ids:
            folder = self.faces_dir / uid
            photos = sorted(folder.glob("*.jpg")) if folder.is_dir() else []
            valid = 0
            for photo in photos:
                img = self.decode(photo.read_bytes())
                if img is None:
                    continue
                faces = self.detect(img)
                if len(faces) == 0:
                    log.warning("Aucun visage trouvé sur %s", photo)
                    continue
                biggest = max(faces, key=lambda f: f[2] * f[3])
                known.setdefault(uid, []).append(self.feature(img, biggest))
                valid += 1
            status[uid] = {"photos": len(photos), "valid": valid}
        self.known = known
        self.status = status
        log.info("Visages chargés : %s", {u: s["valid"] for u, s in status.items()})

    # ------------------------------------------------------------ analysis
    def analyze(self, jpeg: bytes) -> list[FaceResult]:
        img = self.decode(jpeg)
        if img is None:
            return []
        results = []
        for face in self.detect(img):
            x, y, w, h = (int(v) for v in face[:4])
            if min(w, h) < MIN_FACE_PX:
                continue
            feat = self.feature(img, face)
            best_user, best_score = None, 0.0
            for uid, feats in self.known.items():
                for ref in feats:
                    score = float(self.recognizer.match(feat, ref, cv2.FaceRecognizerSF_FR_COSINE))
                    if score > best_score:
                        best_user, best_score = uid, score
            results.append(FaceResult(best_user if best_score >= self.threshold else None, best_score, (x, y, w, h)))
        return results
