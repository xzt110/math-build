"""配置驱动的通用表格回归/分类基线。

此脚本用于快速建立公平比较的起点，不适合直接替代时间序列、空间、
分组、重复测量、机理或优化问题的专用验证方案。
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
)
from sklearn.model_selection import GroupShuffleSplit, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行通用表格基线。")
    parser.add_argument(
        "--config",
        type=Path,
        default=PROJECT_ROOT / "config" / "modeling.json",
    )
    return parser.parse_args()


def inside_project(relative: str) -> Path:
    path = (PROJECT_ROOT / relative).resolve()
    try:
        path.relative_to(PROJECT_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(f"配置路径超出项目根目录：{relative}") from exc
    return path


def load_config(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(
            f"找不到建模配置：{path}\n"
            "请先复制 config/modeling.example.json 为 config/modeling.json 并填写。"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def split_data(
    frame: pd.DataFrame,
    target: str,
    features: list[str],
    split: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series, pd.Index]:
    strategy = split.get("strategy", "random")
    test_size = float(split.get("test_size", 0.2))
    if not 0 < test_size < 1:
        raise ValueError("test_size 必须位于 0 和 1 之间。")

    if strategy == "time":
        time_column = split.get("time_column")
        if not time_column or time_column not in frame.columns:
            raise ValueError("时间切分需要有效的 split.time_column。")
        ordered = frame.copy()
        ordered[time_column] = pd.to_datetime(ordered[time_column], errors="coerce")
        if ordered[time_column].isna().any():
            raise ValueError("时间列中存在无法解析的值。")
        ordered = ordered.sort_values(time_column, kind="mergesort")
        cut = max(1, min(len(ordered) - 1, int(len(ordered) * (1 - test_size))))
        train = ordered.iloc[:cut]
        test = ordered.iloc[cut:]
        return train[features], test[features], train[target], test[target], test.index

    if strategy == "group":
        group_column = split.get("group_column")
        if not group_column or group_column not in frame.columns:
            raise ValueError("分组切分需要有效的 split.group_column。")
        splitter = GroupShuffleSplit(
            n_splits=1,
            test_size=test_size,
            random_state=int(split.get("random_state", 42)),
        )
        train_position, test_position = next(
            splitter.split(frame, groups=frame[group_column])
        )
        train = frame.iloc[train_position]
        test = frame.iloc[test_position]
        return train[features], test[features], train[target], test[target], test.index

    if strategy != "random":
        raise ValueError("split.strategy 只支持 random、time 或 group。")

    indices = frame.index.to_numpy()
    stratify = None
    if split.get("stratify", False):
        stratify = frame[target]
    train_idx, test_idx = train_test_split(
        indices,
        test_size=test_size,
        random_state=int(split.get("random_state", 42)),
        stratify=stratify,
    )
    train = frame.loc[train_idx]
    test = frame.loc[test_idx]
    return train[features], test[features], train[target], test[target], test.index


def preprocessor(frame: pd.DataFrame) -> ColumnTransformer:
    numeric = frame.select_dtypes(include="number").columns.tolist()
    categorical = [column for column in frame.columns if column not in numeric]
    transformers: list[tuple[str, Pipeline, list[str]]] = []

    if numeric:
        transformers.append(
            (
                "numeric",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="median")),
                        ("scale", StandardScaler()),
                    ]
                ),
                numeric,
            )
        )
    if categorical:
        transformers.append(
            (
                "categorical",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="most_frequent")),
                        ("encode", OneHotEncoder(handle_unknown="ignore")),
                    ]
                ),
                categorical,
            )
        )
    if not transformers:
        raise ValueError("没有可用特征。")
    return ColumnTransformer(transformers)


def regression_metrics(y_true: pd.Series, prediction: np.ndarray) -> dict[str, float]:
    return {
        "rmse": float(math.sqrt(mean_squared_error(y_true, prediction))),
        "mae": float(mean_absolute_error(y_true, prediction)),
        "r2": float(r2_score(y_true, prediction)),
        "bias": float(np.mean(np.asarray(prediction) - np.asarray(y_true))),
    }


def classification_metrics(y_true: pd.Series, prediction: np.ndarray) -> dict[str, float]:
    return {
        "accuracy": float(accuracy_score(y_true, prediction)),
        "f1_weighted": float(f1_score(y_true, prediction, average="weighted")),
    }


def main() -> None:
    args = parse_args()
    config = load_config(args.config.resolve())
    input_file = inside_project(config["input_file"])
    if not input_file.is_file():
        raise FileNotFoundError(f"找不到建模数据：{input_file}")

    frame = pd.read_csv(input_file, low_memory=False)
    target = config["target"]
    if target not in frame.columns:
        raise ValueError(f"目标列不存在：{target}")
    frame = frame.loc[frame[target].notna()].copy()
    if len(frame) < 10:
        raise ValueError("有效目标样本少于 10 条，不适合运行通用基线。")

    features = config.get("features") or [column for column in frame.columns if column != target]
    missing_features = [column for column in features if column not in frame.columns]
    if missing_features:
        raise ValueError(f"特征不存在：{missing_features}")

    split = config.get("split", {})
    X_train, X_test, y_train, y_test, test_index = split_data(
        frame, target, features, split
    )
    task_type = config.get("task_type", "regression")
    random_state = int(split.get("random_state", 42))

    if task_type == "regression":
        candidates = {
            "DummyMedian": DummyRegressor(strategy="median"),
            "Ridge": Ridge(alpha=1.0),
            "RandomForest": RandomForestRegressor(
                n_estimators=300,
                min_samples_leaf=2,
                random_state=random_state,
                n_jobs=-1,
            ),
        }
        metric_function = regression_metrics
        primary_metric = "rmse"
        choose = min
    elif task_type == "classification":
        candidates = {
            "DummyMostFrequent": DummyClassifier(strategy="most_frequent"),
            "LogisticRegression": LogisticRegression(max_iter=2000),
            "RandomForest": RandomForestClassifier(
                n_estimators=300,
                min_samples_leaf=2,
                random_state=random_state,
                n_jobs=-1,
                class_weight="balanced",
            ),
        }
        metric_function = classification_metrics
        primary_metric = "f1_weighted"
        choose = max
    else:
        raise ValueError("task_type 只支持 regression 或 classification。")

    records: list[dict[str, Any]] = []
    fitted: dict[str, Pipeline] = {}
    predictions: dict[str, np.ndarray] = {}
    for name, estimator in candidates.items():
        pipeline = Pipeline(
            [("preprocess", preprocessor(X_train)), ("model", estimator)]
        )
        pipeline.fit(X_train, y_train)
        prediction = pipeline.predict(X_test)
        metrics = metric_function(y_test, prediction)
        records.append({"model": name, **metrics})
        fitted[name] = pipeline
        predictions[name] = prediction

    best_record = choose(records, key=lambda item: item[primary_metric])
    best_name = best_record["model"]
    outputs = config.get("outputs", {})
    metrics_file = inside_project(outputs.get("metrics", "results/baseline_metrics.json"))
    prediction_file = inside_project(outputs.get("predictions", "results/baseline_predictions.csv"))
    model_file = inside_project(outputs.get("model", "models/baseline_best.joblib"))
    for path in [metrics_file, prediction_file, model_file]:
        path.parent.mkdir(parents=True, exist_ok=True)

    report = {
        "task_type": task_type,
        "target": target,
        "features": features,
        "split": split,
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "primary_metric": primary_metric,
        "best_model": best_name,
        "models": records,
        "warning": "基线结果只有在切分方式符合真实场景时才有意义。",
    }
    metrics_file.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    prediction_frame = pd.DataFrame(
        {"row_index": test_index, "actual": y_test.to_numpy()}
    )
    for name, values in predictions.items():
        prediction_frame[f"prediction_{name}"] = values
    prediction_frame.to_csv(prediction_file, index=False, encoding="utf-8-sig")
    joblib.dump(fitted[best_name], model_file)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n指标：{metrics_file}")
    print(f"预测：{prediction_file}")
    print(f"最佳模型：{model_file}")


if __name__ == "__main__":
    main()
