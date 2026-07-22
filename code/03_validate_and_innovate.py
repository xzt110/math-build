"""模型适用性验证、经典算法改进与消融比较。

流程：
1. 按 modeling.json 留出最终测试集；
2. 只在训练区内做交叉验证或滚动时间验证并选择模型；
3. 比较经典模型、OOF 残差混合模型和 OOF 自适应融合模型；
4. 最终测试集只检查一次；
5. 输出稳定性、过拟合、偏差、约束、置信区间和创新有效性判定。

回归创新：
- ResidualHybrid：经典模型预测主体趋势，第二模型学习交叉验证残差；
- AdaptiveBlend：用交叉验证预测自动学习两个经典模型的融合权重。

分类创新：
- Stacking：Logistic 与 RandomForest 的输出交给 Logistic 元模型。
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
from sklearn.base import BaseEstimator, RegressorMixin, clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    RandomForestClassifier,
    RandomForestRegressor,
    StackingClassifier,
)
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    r2_score,
    recall_score,
)
from sklearn.model_selection import (
    KFold,
    GroupKFold,
    GroupShuffleSplit,
    RepeatedKFold,
    RepeatedStratifiedKFold,
    StratifiedKFold,
    TimeSeriesSplit,
    cross_validate,
    train_test_split,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="验证模型适用性并比较创新改进。")
    parser.add_argument(
        "--modeling-config",
        type=Path,
        default=PROJECT_ROOT / "config" / "modeling.json",
    )
    parser.add_argument(
        "--validation-config",
        type=Path,
        default=PROJECT_ROOT / "config" / "validation.json",
    )
    return parser.parse_args()


def inside_project(relative: str) -> Path:
    path = (PROJECT_ROOT / relative).resolve()
    try:
        path.relative_to(PROJECT_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(f"配置路径超出项目根目录：{relative}") from exc
    return path


def read_json(path: Path, example_name: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(
            f"找不到配置：{path}\n请复制 {example_name} 后再填写。"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def make_preprocessor(frame: pd.DataFrame) -> ColumnTransformer:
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


def split_frame(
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
            raise ValueError("时间列存在无法解析的值。")
        ordered = ordered.sort_values(time_column, kind="mergesort")
        cut = max(1, min(len(ordered) - 1, int(len(ordered) * (1 - test_size))))
        train, test = ordered.iloc[:cut], ordered.iloc[cut:]
    elif strategy == "group":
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
        train, test = frame.iloc[train_position], frame.iloc[test_position]
    elif strategy == "random":
        indices = frame.index.to_numpy()
        stratify = frame[target] if split.get("stratify", False) else None
        train_idx, test_idx = train_test_split(
            indices,
            test_size=test_size,
            random_state=int(split.get("random_state", 42)),
            stratify=stratify,
        )
        train, test = frame.loc[train_idx], frame.loc[test_idx]
    else:
        raise ValueError("split.strategy 只支持 random、time 或 group。")

    return train[features], test[features], train[target], test[target], test.index


def inner_splitter(strategy: str, folds: int, random_state: int) -> Any:
    if strategy == "time":
        return TimeSeriesSplit(n_splits=folds)
    return KFold(n_splits=folds, shuffle=True, random_state=random_state)


def oof_prediction(
    estimator: Any,
    X: Any,
    y: np.ndarray,
    splitter: Any,
) -> tuple[np.ndarray, np.ndarray]:
    prediction = np.full(len(y), np.nan, dtype=float)
    for train_index, validation_index in splitter.split(X, y):
        fitted = clone(estimator).fit(X[train_index], y[train_index])
        prediction[validation_index] = fitted.predict(X[validation_index])
    valid = np.isfinite(prediction)
    if valid.sum() < max(5, len(y) // 3):
        raise ValueError("用于创新模型的 OOF 预测覆盖不足。")
    return prediction, valid


class ResidualHybridRegressor(RegressorMixin, BaseEstimator):
    """用 OOF 残差训练修正模型，避免直接学习训练集残差造成泄漏。"""

    def __init__(
        self,
        base_estimator: Any | None = None,
        residual_estimator: Any | None = None,
        cv: int = 4,
        cv_strategy: str = "random",
        random_state: int = 42,
    ) -> None:
        self.base_estimator = base_estimator
        self.residual_estimator = residual_estimator
        self.cv = cv
        self.cv_strategy = cv_strategy
        self.random_state = random_state

    def fit(self, X: Any, y: Any) -> "ResidualHybridRegressor":
        target = np.asarray(y, dtype=float)
        base = (
            self.base_estimator
            if self.base_estimator is not None
            else Ridge(alpha=1.0)
        )
        residual = (
            self.residual_estimator
            if self.residual_estimator is not None
            else RandomForestRegressor(
                n_estimators=200,
                min_samples_leaf=3,
                random_state=self.random_state,
                n_jobs=-1,
            )
        )
        splitter = inner_splitter(
            self.cv_strategy, min(self.cv, max(2, len(target) // 5)), self.random_state
        )
        oof, valid = oof_prediction(base, X, target, splitter)
        self.base_ = clone(base).fit(X, target)
        self.residual_ = clone(residual).fit(X[valid], target[valid] - oof[valid])
        return self

    def predict(self, X: Any) -> np.ndarray:
        return np.asarray(self.base_.predict(X)) + np.asarray(self.residual_.predict(X))


class AdaptiveBlendRegressor(RegressorMixin, BaseEstimator):
    """在 OOF 预测上学习两个经典模型的权重，再用全训练集重拟合。"""

    def __init__(
        self,
        estimator_a: Any | None = None,
        estimator_b: Any | None = None,
        cv: int = 4,
        cv_strategy: str = "random",
        random_state: int = 42,
        weight_steps: int = 21,
    ) -> None:
        self.estimator_a = estimator_a
        self.estimator_b = estimator_b
        self.cv = cv
        self.cv_strategy = cv_strategy
        self.random_state = random_state
        self.weight_steps = weight_steps

    def fit(self, X: Any, y: Any) -> "AdaptiveBlendRegressor":
        target = np.asarray(y, dtype=float)
        model_a = (
            self.estimator_a
            if self.estimator_a is not None
            else Ridge(alpha=1.0)
        )
        model_b = (
            self.estimator_b
            if self.estimator_b is not None
            else RandomForestRegressor(
                n_estimators=200,
                min_samples_leaf=3,
                random_state=self.random_state,
                n_jobs=-1,
            )
        )
        splitter_a = inner_splitter(
            self.cv_strategy, min(self.cv, max(2, len(target) // 5)), self.random_state
        )
        splitter_b = inner_splitter(
            self.cv_strategy, min(self.cv, max(2, len(target) // 5)), self.random_state
        )
        pred_a, valid_a = oof_prediction(model_a, X, target, splitter_a)
        pred_b, valid_b = oof_prediction(model_b, X, target, splitter_b)
        valid = valid_a & valid_b
        weights = np.linspace(0.0, 1.0, self.weight_steps)
        errors = [
            mean_squared_error(
                target[valid], weight * pred_a[valid] + (1 - weight) * pred_b[valid]
            )
            for weight in weights
        ]
        self.weight_a_ = float(weights[int(np.argmin(errors))])
        self.model_a_ = clone(model_a).fit(X, target)
        self.model_b_ = clone(model_b).fit(X, target)
        return self

    def predict(self, X: Any) -> np.ndarray:
        return (
            self.weight_a_ * np.asarray(self.model_a_.predict(X))
            + (1 - self.weight_a_) * np.asarray(self.model_b_.predict(X))
        )


def regression_metrics(y_true: Any, prediction: Any) -> dict[str, float]:
    true = np.asarray(y_true, dtype=float)
    pred = np.asarray(prediction, dtype=float)
    error = pred - true
    return {
        "rmse": float(math.sqrt(mean_squared_error(true, pred))),
        "mae": float(mean_absolute_error(true, pred)),
        "r2": float(r2_score(true, pred)),
        "bias": float(np.mean(error)),
        "p90_absolute_error": float(np.quantile(np.abs(error), 0.9)),
    }


def classification_metrics(y_true: Any, prediction: Any) -> dict[str, float]:
    return {
        "accuracy": float(accuracy_score(y_true, prediction)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, prediction)),
        "f1_weighted": float(f1_score(y_true, prediction, average="weighted")),
        "f1_macro": float(f1_score(y_true, prediction, average="macro")),
        "precision_weighted": float(
            precision_score(y_true, prediction, average="weighted", zero_division=0)
        ),
        "recall_weighted": float(
            recall_score(y_true, prediction, average="weighted", zero_division=0)
        ),
    }


def bootstrap_interval(
    y_true: Any,
    prediction: Any,
    task_type: str,
    iterations: int,
    random_state: int,
) -> dict[str, float]:
    true = np.asarray(y_true)
    pred = np.asarray(prediction)
    rng = np.random.default_rng(random_state)
    values: list[float] = []
    for _ in range(iterations):
        index = rng.integers(0, len(true), len(true))
        if task_type == "regression":
            value = math.sqrt(mean_squared_error(true[index], pred[index]))
        else:
            value = f1_score(true[index], pred[index], average="weighted")
        values.append(float(value))
    return {
        "lower_95": float(np.quantile(values, 0.025)),
        "median": float(np.quantile(values, 0.5)),
        "upper_95": float(np.quantile(values, 0.975)),
    }


def constraint_violations(prediction: Any, bounds: dict[str, Any]) -> dict[str, float | int]:
    pred = np.asarray(prediction, dtype=float)
    invalid = ~np.isfinite(pred)
    lower = bounds.get("min")
    upper = bounds.get("max")
    if lower is not None:
        invalid |= pred < float(lower)
    if upper is not None:
        invalid |= pred > float(upper)
    return {
        "count": int(invalid.sum()),
        "pct": float(invalid.mean() * 100),
    }


def durbin_watson(errors: np.ndarray) -> float | None:
    denominator = float(np.sum(errors**2))
    if denominator <= 0 or len(errors) < 2:
        return None
    return float(np.sum(np.diff(errors) ** 2) / denominator)


def model_candidates(
    task_type: str,
    random_state: int,
    inner_strategy: str,
    inner_folds: int,
    forest_trees: int,
) -> dict[str, tuple[str, Any]]:
    if task_type == "regression":
        ridge = Ridge(alpha=1.0)
        forest = RandomForestRegressor(
            n_estimators=forest_trees,
            min_samples_leaf=2,
            random_state=random_state,
            n_jobs=-1,
        )
        return {
            "Ridge": ("classic", ridge),
            "RandomForest": ("classic", forest),
            "ResidualHybrid_Ridge_RF": (
                "innovation",
                ResidualHybridRegressor(
                    base_estimator=ridge,
                    residual_estimator=forest,
                    cv=inner_folds,
                    cv_strategy=inner_strategy,
                    random_state=random_state,
                ),
            ),
            "AdaptiveBlend_Ridge_RF": (
                "innovation",
                AdaptiveBlendRegressor(
                    estimator_a=ridge,
                    estimator_b=forest,
                    cv=inner_folds,
                    cv_strategy=inner_strategy,
                    random_state=random_state,
                ),
            ),
        }

    if task_type == "classification":
        logistic = LogisticRegression(max_iter=2000, class_weight="balanced")
        forest = RandomForestClassifier(
            n_estimators=forest_trees,
            min_samples_leaf=2,
            random_state=random_state,
            n_jobs=-1,
            class_weight="balanced",
        )
        stack = StackingClassifier(
            estimators=[("logistic", logistic), ("forest", forest)],
            final_estimator=LogisticRegression(max_iter=2000),
            cv=inner_folds,
            stack_method="auto",
        )
        return {
            "LogisticRegression": ("classic", logistic),
            "RandomForest": ("classic", forest),
            "Stacking_Logistic_RF": ("innovation", stack),
        }
    raise ValueError("task_type 只支持 regression 或 classification。")


def outer_splitter(
    task_type: str,
    strategy: str,
    folds: int,
    repeats: int,
    random_state: int,
) -> Any:
    if strategy == "time":
        return TimeSeriesSplit(n_splits=folds)
    if strategy == "group":
        return GroupKFold(n_splits=folds)
    if task_type == "classification":
        return RepeatedStratifiedKFold(
            n_splits=folds, n_repeats=repeats, random_state=random_state
        )
    return RepeatedKFold(
        n_splits=folds, n_repeats=repeats, random_state=random_state
    )


def markdown_report(report: dict[str, Any]) -> str:
    lines = [
        "# 模型适用性与创新验证报告",
        "",
        f"- 任务类型：`{report['task_type']}`",
        f"- 推荐模型：`{report['recommended_model']}`",
        f"- 适用性结论：**{report['suitability']['verdict']}**",
        f"- 创新结论：**{report['innovation']['verdict']}**",
        "",
        "## 判定理由",
        "",
    ]
    for reason in report["suitability"]["reasons"]:
        lines.append(f"- {reason}")
    lines.extend(
        [
            "",
            "## 公平消融比较",
            "",
            "| 模型 | 类型 | CV 主指标 | CV 标准差 | 训练主指标 | 最终留出主指标 |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for model in report["models"]:
        lines.append(
            f"| {model['model']} | {model['family']} | "
            f"{model['cv_primary_mean']:.6g} | {model['cv_primary_std']:.6g} | "
            f"{model['train_primary_mean']:.6g} | {model['holdout_primary']:.6g} |"
        )
    lines.extend(
        [
            "",
            "## 创新说明",
            "",
            report["innovation"]["explanation"],
            "",
            "## 使用边界",
            "",
            "本报告只能证明模型在当前数据、切分和指标下是否稳定。若真实应用场景是时间、空间、分组或重复测量，必须采用相应切分；最终测试集不得反复参与调参。",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    args = parse_args()
    modeling = read_json(args.modeling_config.resolve(), "config/modeling.example.json")
    validation = read_json(
        args.validation_config.resolve(), "config/validation.example.json"
    )
    input_file = inside_project(modeling["input_file"])
    frame = pd.read_csv(input_file, low_memory=False)
    target = modeling["target"]
    if target not in frame.columns:
        raise ValueError(f"目标列不存在：{target}")
    frame = frame.loc[frame[target].notna()].copy()
    if len(frame) < 30:
        raise ValueError("有效样本少于 30，无法可靠执行交叉验证与创新比较。")

    features = modeling.get("features") or [column for column in frame if column != target]
    missing = [column for column in features if column not in frame.columns]
    if missing:
        raise ValueError(f"特征不存在：{missing}")

    task_type = modeling.get("task_type", "regression")
    split = modeling.get("split", {})
    strategy = split.get("strategy", "random")
    random_state = int(split.get("random_state", 42))
    folds = int(validation.get("cv_folds", 5))
    repeats = 1 if strategy == "time" else int(validation.get("cv_repeats", 2))
    X_train, X_test, y_train, y_test, test_index = split_frame(
        frame, target, features, split
    )
    if len(X_train) < folds * 3:
        raise ValueError("训练样本相对 cv_folds 太少，请减少折数或增加数据。")

    inner_strategy = strategy if strategy in {"random", "time"} else "random"
    candidates = model_candidates(
        task_type,
        random_state,
        inner_strategy,
        min(4, folds),
        int(validation.get("forest_trees", 150)),
    )
    cv = outer_splitter(task_type, strategy, folds, repeats, random_state)
    groups_train = None
    if strategy == "group":
        group_column = split["group_column"]
        groups_train = frame.loc[X_train.index, group_column]
        if groups_train.nunique() < folds:
            raise ValueError("训练区的独立组数少于 cv_folds。")
    if task_type == "regression":
        scoring = {
            "rmse": "neg_root_mean_squared_error",
            "mae": "neg_mean_absolute_error",
            "r2": "r2",
        }
        primary = "rmse"
        lower_is_better = True
        metric_function = regression_metrics
    else:
        scoring = {
            "f1_weighted": "f1_weighted",
            "f1_macro": "f1_macro",
            "accuracy": "accuracy",
            "balanced_accuracy": "balanced_accuracy",
        }
        primary = "f1_weighted"
        lower_is_better = False
        metric_function = classification_metrics

    model_rows: list[dict[str, Any]] = []
    fold_rows: list[dict[str, Any]] = []
    fitted: dict[str, Pipeline] = {}
    holdout_predictions: dict[str, np.ndarray] = {}

    for name, (family, estimator) in candidates.items():
        print(f"验证模型：{name}")
        pipeline = Pipeline(
            [("preprocess", make_preprocessor(X_train)), ("model", estimator)]
        )
        scores = cross_validate(
            pipeline,
            X_train,
            y_train,
            cv=cv,
            groups=groups_train,
            scoring=scoring,
            return_train_score=True,
            error_score="raise",
            n_jobs=1,
        )
        pipeline.fit(X_train, y_train)
        prediction = pipeline.predict(X_test)
        holdout = metric_function(y_test, prediction)
        fitted[name] = pipeline
        holdout_predictions[name] = np.asarray(prediction)

        test_values = np.asarray(scores[f"test_{primary}"], dtype=float)
        train_values = np.asarray(scores[f"train_{primary}"], dtype=float)
        if lower_is_better:
            test_values = -test_values
            train_values = -train_values
        for fold_index, (test_value, train_value) in enumerate(
            zip(test_values, train_values), start=1
        ):
            fold_rows.append(
                {
                    "model": name,
                    "family": family,
                    "fold": fold_index,
                    f"validation_{primary}": float(test_value),
                    f"train_{primary}": float(train_value),
                }
            )

        cv_mean = float(np.mean(test_values))
        cv_std = float(np.std(test_values, ddof=1)) if len(test_values) >= 2 else 0.0
        train_mean = float(np.mean(train_values))
        model_rows.append(
            {
                "model": name,
                "family": family,
                "cv_primary_mean": cv_mean,
                "cv_primary_std": cv_std,
                "cv_coefficient_of_variation": cv_std / max(abs(cv_mean), 1e-12),
                "train_primary_mean": train_mean,
                "holdout_primary": float(holdout[primary]),
                "holdout_metrics": holdout,
            }
        )

    cv_winner = (
        min(model_rows, key=lambda row: row["cv_primary_mean"])
        if lower_is_better
        else max(model_rows, key=lambda row: row["cv_primary_mean"])
    )
    classic_rows = [row for row in model_rows if row["family"] == "classic"]
    classic_best = (
        min(classic_rows, key=lambda row: row["cv_primary_mean"])
        if lower_is_better
        else max(classic_rows, key=lambda row: row["cv_primary_mean"])
    )
    innovation_rows = [row for row in model_rows if row["family"] == "innovation"]
    innovation_best = (
        min(innovation_rows, key=lambda row: row["cv_primary_mean"])
        if lower_is_better
        else max(innovation_rows, key=lambda row: row["cv_primary_mean"])
    )

    if lower_is_better:
        innovation_improvement = (
            (classic_best["cv_primary_mean"] - innovation_best["cv_primary_mean"])
            / max(classic_best["cv_primary_mean"], 1e-12)
            * 100
        )
    else:
        innovation_improvement = (
            (innovation_best["cv_primary_mean"] - classic_best["cv_primary_mean"])
            / max(abs(classic_best["cv_primary_mean"]), 1e-12)
            * 100
        )

    bounds = validation.get("prediction_bounds", {})
    gates = validation.get("gates", {})

    def assess(row: dict[str, Any]) -> dict[str, Any]:
        prediction = holdout_predictions[row["model"]]
        if lower_is_better:
            gap_value = max(
                0.0,
                (row["cv_primary_mean"] - row["train_primary_mean"])
                / max(row["cv_primary_mean"], 1e-12),
            )
            degradation = max(
                0.0,
                (row["holdout_primary"] - row["cv_primary_mean"])
                / max(row["cv_primary_mean"], 1e-12),
            )
        else:
            gap_value = max(0.0, row["train_primary_mean"] - row["cv_primary_mean"])
            degradation = max(0.0, row["cv_primary_mean"] - row["holdout_primary"])

        violation = (
            constraint_violations(prediction, bounds)
            if task_type == "regression"
            else {"count": 0, "pct": 0.0}
        )
        model_checks = {
            "cv_stability": row["cv_coefficient_of_variation"]
            <= float(gates.get("max_cv_coefficient_of_variation", 0.25)),
            "train_validation_gap": gap_value
            <= float(gates.get("max_train_validation_gap", 0.30)),
            "holdout_agreement": degradation
            <= float(gates.get("max_holdout_degradation", 0.25)),
            "constraint_compliance": violation["pct"]
            <= float(gates.get("max_constraint_violation_pct", 0.0)),
        }
        diagnostics: dict[str, Any] | None = None
        if task_type == "regression":
            errors = prediction.astype(float) - np.asarray(y_test, dtype=float)
            relative_bias = abs(float(np.mean(errors))) / max(
                float(np.std(np.asarray(y_test, dtype=float))), 1e-12
            )
            model_checks["relative_bias"] = relative_bias <= float(
                gates.get("max_relative_bias", 0.10)
            )
            correlation = (
                float(np.corrcoef(prediction.astype(float), errors)[0, 1])
                if len(errors) >= 3
                and np.std(prediction.astype(float)) > 0
                and np.std(errors) > 0
                else None
            )
            diagnostics = {
                "relative_bias": relative_bias,
                "error_prediction_correlation": correlation,
                "durbin_watson_if_ordered": (
                    durbin_watson(errors) if strategy == "time" else None
                ),
            }
        return {
            "checks": model_checks,
            "train_validation_gap": gap_value,
            "holdout_degradation": degradation,
            "constraint_violations": violation,
            "residual_diagnostics": diagnostics,
        }

    innovation_assessment = assess(innovation_best)
    min_improvement = float(gates.get("min_innovation_improvement_pct", 2.0))
    innovation_internal_checks = {
        name: innovation_assessment["checks"][name]
        for name in ["cv_stability", "train_validation_gap"]
    }
    innovation_accepted = (
        innovation_improvement >= min_improvement
        and all(innovation_internal_checks.values())
    )
    recommended = innovation_best if innovation_accepted else classic_best
    final_assessment = assess(recommended)
    checks = final_assessment["checks"]
    passed = sum(checks.values())
    if passed == len(checks):
        verdict = "适合当前场景"
    elif passed >= max(1, len(checks) - 2):
        verdict = "有条件适合，需要说明风险"
    else:
        verdict = "当前证据不足，不建议作为主模型"
    reasons = [
        f"{'通过' if value else '未通过'}：{name}"
        for name, value in checks.items()
    ]

    innovation_verdict = "创新有效，可作为主模型" if innovation_accepted else "创新未通过，保留经典模型或继续验证"
    innovation_explanation = (
        f"最佳创新候选 {innovation_best['model']} 相对最佳经典模型的交叉验证主指标改善为 "
        f"{innovation_improvement:.3f}%。只有改善不低于 {min_improvement:.3f}%，"
        "且训练区内部的稳定性与过拟合门槛通过，才允许选择创新结构；"
        "最终留出集只用于外部适用性审计，不参与选模。"
    )

    best_prediction = holdout_predictions[recommended["model"]]
    bootstrap = bootstrap_interval(
        y_test,
        best_prediction,
        task_type,
        int(validation.get("bootstrap_iterations", 300)),
        random_state,
    )
    report = {
        "task_type": task_type,
        "target": target,
        "features": features,
        "split": split,
        "selection_rule": "只使用训练区交叉验证与内部门槛选择模型；最终留出集只审计适用性",
        "primary_metric": primary,
        "train_rows": int(len(X_train)),
        "holdout_rows": int(len(X_test)),
        "cv_winner": cv_winner["model"],
        "recommended_model": recommended["model"],
        "best_classic_model": classic_best["model"],
        "models": model_rows,
        "suitability": {
            "verdict": verdict,
            "checks": checks,
            "reasons": reasons,
            "train_validation_gap": final_assessment["train_validation_gap"],
            "holdout_degradation": final_assessment["holdout_degradation"],
            "constraint_violations": final_assessment["constraint_violations"],
            "bootstrap_primary_metric_95_interval": bootstrap,
            "residual_diagnostics": final_assessment["residual_diagnostics"],
        },
        "innovation": {
            "verdict": innovation_verdict,
            "accepted": innovation_accepted,
            "candidate": innovation_best["model"],
            "candidate_checks": innovation_assessment["checks"],
            "selection_internal_checks": innovation_internal_checks,
            "improvement_over_best_classic_pct": innovation_improvement,
            "explanation": innovation_explanation,
        },
    }

    outputs = validation.get("outputs", {})
    report_json = inside_project(outputs.get("report_json", "results/model_validation.json"))
    report_md = inside_project(outputs.get("report_markdown", "results/model_validation.md"))
    comparison_csv = inside_project(outputs.get("comparison_csv", "results/model_comparison.csv"))
    folds_csv = inside_project(outputs.get("folds_csv", "results/model_validation_folds.csv"))
    predictions_csv = inside_project(outputs.get("predictions_csv", "results/model_validation_predictions.csv"))
    model_file = inside_project(outputs.get("model", "models/validated_best.joblib"))
    for path in [report_json, report_md, comparison_csv, folds_csv, predictions_csv, model_file]:
        path.parent.mkdir(parents=True, exist_ok=True)

    report_json.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report_md.write_text(markdown_report(report), encoding="utf-8")
    pd.DataFrame(
        [{key: value for key, value in row.items() if key != "holdout_metrics"} for row in model_rows]
    ).to_csv(comparison_csv, index=False, encoding="utf-8-sig")
    pd.DataFrame(fold_rows).to_csv(folds_csv, index=False, encoding="utf-8-sig")
    prediction_frame = pd.DataFrame(
        {"row_index": test_index, "actual": np.asarray(y_test)}
    )
    for name, prediction in holdout_predictions.items():
        prediction_frame[f"prediction_{name}"] = prediction
    prediction_frame.to_csv(predictions_csv, index=False, encoding="utf-8-sig")
    joblib.dump(fitted[recommended["model"]], model_file)

    print(f"推荐模型：{recommended['model']}")
    print(f"适用性：{verdict}")
    print(f"创新判定：{innovation_verdict}")
    print(f"报告：{report_md}")


if __name__ == "__main__":
    main()
