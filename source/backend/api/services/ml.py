"""Pre-final-exam contract (early-v1).

Four finite 0–100 inputs predict final_grade. Missing models never auto-train.
Outputs outside 0–100 or non-finite outputs fail with HTTP 503, without storage;
valid scores are rounded to two decimals before letter-grade assignment.
Only explicitly prepared, trusted early-v1 artifacts may be deserialized.
Training RMSE is descriptive in-sample error, not scientific validation.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from django.conf import settings
from sklearn.compose import ColumnTransformer
from rest_framework.exceptions import APIException
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

logger = logging.getLogger(__name__)

FEATURE_COLUMNS = [
    "attendance",
    "quiz_score",
    "assignment_score",
    "midterm_score",
]
TARGET_COLUMN = "final_grade"
MODEL_VERSION = "early-v1"
MODEL_FILENAME = "grade_predictor_early_v1.pkl"


class ModelUnavailable(APIException):
    status_code = 503
    default_detail = "A compatible four-feature model is unavailable. Explicit model preparation is required."
    default_code = "model_unavailable"


class InvalidPrediction(APIException):
    status_code = 503
    default_detail = "The model produced an invalid score; no prediction was saved. Scores must be finite and within 0–100."
    default_code = "invalid_prediction"


def validate_features(df: pd.DataFrame) -> pd.DataFrame:
    missing = [col for col in FEATURE_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Input data is missing required columns: {missing}")
    if df.empty:
        raise ValueError("At least one input row is required.")
    features = df[FEATURE_COLUMNS]
    if features.map(lambda value: isinstance(value, (bool, np.bool_))).any().any():
        raise ValueError("Scores must be numeric values, not booleans.")
    try:
        features = features.apply(pd.to_numeric, errors="raise").astype(float)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("Scores must be finite numbers in the range 0–100.") from exc
    if not np.isfinite(features.to_numpy()).all() or ((features < 0) | (features > 100)).any().any():
        raise ValueError("Scores must be finite numbers in the range 0–100.")
    return features


GRADE_BUCKETS = {
    "A": (85, 100),
    "B": (70, 85),
    "C": (55, 70),
    "D": (40, 55),
    "F": (0, 40),
}


class GradePredictor:
    def __init__(self, model_path: Path):
        self.model_path = model_path
        self.pipeline: Pipeline | None = None
        self.metrics: dict[str, float] = {}
        self._load()

    def _build_pipeline(self) -> Pipeline:
        numeric_transformer = Pipeline(
            steps=[
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
            ]
        )
        preprocessor = ColumnTransformer(
            transformers=[("num", numeric_transformer, FEATURE_COLUMNS)]
        )
        pipeline = Pipeline(
            steps=[
                ("preprocessor", preprocessor),
                ("regressor", LinearRegression()),
            ]
        )
        return pipeline

    def _load(self) -> None:
        # Never deserialize the legacy file, even when instantiated directly.
        if self.model_path.name != MODEL_FILENAME or self.model_path.resolve().name != MODEL_FILENAME:
            raise ModelUnavailable()
        if not self.model_path.exists():
            return
        try:
            data = joblib.load(self.model_path)
            pipeline = data["pipeline"]
            if (data.get("version") != MODEL_VERSION or data.get("features") != FEATURE_COLUMNS
                    or data.get("target") != TARGET_COLUMN
                    or list(pipeline.feature_names_in_) != FEATURE_COLUMNS):
                raise ValueError("Incompatible feature schema")
            self.pipeline = pipeline
            self.metrics = data.get("metrics", {})
        except Exception:
            logger.warning("Versioned early-prediction model is unreadable or incompatible.")
            self.pipeline = None

    def _save(self) -> None:
        if not self.pipeline:
            raise ModelUnavailable()
        payload = {"version": MODEL_VERSION, "features": FEATURE_COLUMNS, "target": TARGET_COLUMN,
                   "pipeline": self.pipeline, "metrics": self.metrics}
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(payload, self.model_path)

    def train(self, df: pd.DataFrame) -> dict[str, float]:
        logger.info("Training ML model on dataset with %s rows", len(df))
        X = validate_features(df)
        if TARGET_COLUMN not in df:
            raise ValueError("Training data requires final_grade.")
        y = pd.to_numeric(df[TARGET_COLUMN], errors="raise")
        if not np.isfinite(y.to_numpy(dtype=float)).all() or ((y < 0) | (y > 100)).any():
            raise ValueError("final_grade must be finite and within 0–100.")
        pipeline = self._build_pipeline()
        pipeline.fit(X, y)
        y_pred = pipeline.predict(X)
        rmse = float(np.sqrt(mean_squared_error(y, y_pred)))
        previous = self.pipeline, self.metrics
        self.pipeline = pipeline
        self.metrics = {"training_rmse": rmse}
        try:
            self._save()
        except Exception:
            self.pipeline, self.metrics = previous
            raise
        logger.info("Model trained successfully with RMSE=%s", rmse)
        return self.metrics

    def predict_scores(self, features: pd.DataFrame) -> list[float]:
        if self.pipeline is None:
            raise ModelUnavailable()
        try:
            raw = np.asarray(self.pipeline.predict(features), dtype=float)
        except Exception as exc:
            raise InvalidPrediction() from exc
        if raw.shape != (len(features),) or not np.isfinite(raw).all() or ((raw < 0) | (raw > 100)).any():
            raise InvalidPrediction()
        return [round(float(score), 2) for score in raw]

    def predict(self, payload: dict[str, float]) -> tuple[str, float]:
        features = validate_features(pd.DataFrame([payload]))
        score = self.predict_scores(features)[0]
        return self._score_to_grade(score), score

    @staticmethod
    def _score_to_grade(score: float) -> str:
        # Reject extrapolation instead of clipping it or assigning an F.
        if not np.isfinite(score) or not 0 <= score <= 100:
            raise InvalidPrediction()
        for grade, (low, high) in GRADE_BUCKETS.items():
            if low <= score <= high:
                return grade
        raise InvalidPrediction()


_predictor: GradePredictor | None = None


def get_predictor() -> GradePredictor:
    global _predictor
    if _predictor is None:
        _predictor = GradePredictor(Path(settings.ML_MODEL_PATH).with_name(MODEL_FILENAME))
    return _predictor


def load_dataset(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing_columns = [col for col in FEATURE_COLUMNS + [TARGET_COLUMN] if col not in df.columns]
    if missing_columns:
        raise ValueError(f"Dataset is missing required columns: {missing_columns}")
    return df


def ensure_model_trained() -> None:
    """Readiness check only: requests must never train implicitly."""
    if get_predictor().pipeline is None:
        raise ModelUnavailable()


def train_from_file(file_path: Path) -> dict[str, float]:
    predictor = get_predictor()
    df = load_dataset(file_path)
    return predictor.train(df)


def predict_grade(payload: dict[str, float]) -> dict[str, float | str | None]:
    validate_features(pd.DataFrame([payload]))
    predictor = get_predictor()
    grade, score = predictor.predict(payload)
    return {
        "predicted_grade": grade,
        "predicted_score": round(score, 2),
        "confidence": None,
    }


def batch_predict_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of the provided dataframe with prediction outputs appended."""
    features = validate_features(df)
    predictor = get_predictor()
    scores = predictor.predict_scores(features)
    # An uploaded reliability column is not a model reliability estimate either.
    result_df = df.drop(columns=["confidence", "confidence_score"], errors="ignore").copy()
    result_df["predicted_grade"] = [predictor._score_to_grade(score) for score in scores]
    result_df["predicted_score"] = scores
    return result_df


def export_metrics() -> str:
    predictor = get_predictor()
    return json.dumps(predictor.metrics, indent=2)
