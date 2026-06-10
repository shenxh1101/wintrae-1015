"""数据验证模块 - 缺测点识别、重复检测、阈值校验、单位转换."""
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, field
from datetime import datetime
import pandas as pd
import numpy as np

from .config import AppConfig
from .file_io import SensorData


@dataclass
class ValidationIssue:
    """验证问题."""
    type: str  # missing, duplicate, out_of_range, invalid_type, unit_issue
    severity: str  # error, warning, info
    message: str
    count: int = 0
    indices: List[int] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        level = {"error": "错误", "warning": "警告", "info": "信息"}[self.severity]
        return f"[{level}] {self.type}: {self.message} ({self.count}处)"


@dataclass
class ValidationResult:
    """验证结果."""
    file_path: str
    device_id: str = ""
    sensor_type: str = ""
    total_rows: int = 0
    valid_rows: int = 0
    issues: List[ValidationIssue] = field(default_factory=list)
    time_range: Optional[Tuple[datetime, datetime]] = None
    statistics: Dict[str, Any] = field(default_factory=dict)

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self.issues)

    @property
    def has_warnings(self) -> bool:
        return any(i.severity == "warning" for i in self.issues)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    @property
    def total_issues(self) -> int:
        return sum(i.count for i in self.issues)

    def summary(self) -> Dict[str, Any]:
        """生成摘要."""
        return {
            "file_path": self.file_path,
            "device_id": self.device_id,
            "sensor_type": self.sensor_type,
            "total_rows": self.total_rows,
            "valid_rows": self.valid_rows,
            "completeness": self.valid_rows / max(self.total_rows, 1) * 100,
            "has_errors": self.has_errors,
            "has_warnings": self.has_warnings,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "total_issue_count": self.total_issues,
            "time_start": str(self.time_range[0]) if self.time_range else "",
            "time_end": str(self.time_range[1]) if self.time_range else "",
            "issue_types": list(set(i.type for i in self.issues)),
            "statistics": self.statistics,
        }


class DataValidator:
    """数据验证器."""

    def __init__(self, config: Optional[AppConfig] = None):
        self.config = config or AppConfig()

    def validate(self, data: SensorData) -> ValidationResult:
        """执行完整验证流程."""
        result = ValidationResult(
            file_path=data.file_path,
            device_id=data.device_id,
            sensor_type=data.sensor_type,
            total_rows=data.row_count,
            time_range=data.time_range
        )

        if data.row_count == 0:
            result.issues.append(ValidationIssue(
                type="empty_file",
                severity="error",
                message="数据文件为空",
                count=0
            ))
            return result

        # 1. 验证基础结构
        self._check_structure(data, result)

        # 2. 检测缺失值
        self._check_missing_values(data, result)

        # 3. 检测重复数据
        self._check_duplicates(data, result)

        # 4. 检测缺测点（时间间隙）
        self._check_time_gaps(data, result)

        # 5. 阈值校验
        self._check_thresholds(data, result)

        # 6. 数据类型验证
        self._check_data_types(data, result)

        # 7. 计算统计信息
        self._compute_statistics(data, result)

        # 计算有效行数
        invalid_mask = set()
        for issue in result.issues:
            if issue.severity == "error" and issue.indices:
                invalid_mask.update(issue.indices)
        result.valid_rows = max(0, data.row_count - len(invalid_mask))

        return result

    def _check_structure(self, data: SensorData, result: ValidationResult):
        """检查数据结构完整性."""
        if not data.time_column:
            result.issues.append(ValidationIssue(
                type="structure",
                severity="warning",
                message="未找到时间戳列，时间相关验证将跳过",
                count=1
            ))
        if not data.value_column:
            result.issues.append(ValidationIssue(
                type="structure",
                severity="error",
                message="未找到数值列，部分验证将跳过",
                count=1
            ))

    def _check_missing_values(self, data: SensorData, result: ValidationResult):
        """检测缺失值."""
        df = data.df
        critical_cols = []
        if data.time_column:
            critical_cols.append(data.time_column)
        if data.value_column:
            critical_cols.append(data.value_column)

        for col in critical_cols:
            missing_idx = df.index[df[col].isna()].tolist()
            if missing_idx:
                result.issues.append(ValidationIssue(
                    type="missing",
                    severity="error" if col == data.value_column else "warning",
                    message=f"列 '{col}' 存在缺失值",
                    count=len(missing_idx),
                    indices=missing_idx,
                    details={"column": col}
                ))

        # 其他列的缺失值
        for col in df.columns:
            if col in critical_cols:
                continue
            missing_count = df[col].isna().sum()
            if missing_count > 0 and missing_count > len(df) * 0.1:
                result.issues.append(ValidationIssue(
                    type="missing",
                    severity="info",
                    message=f"列 '{col}' 缺失值比例较高 ({missing_count}/{len(df)})",
                    count=missing_count
                ))

    def _check_duplicates(self, data: SensorData, result: ValidationResult):
        """检测重复数据."""
        df = data.df

        # 完全重复行
        dup_mask = df.duplicated(keep='first')
        dup_count = dup_mask.sum()
        if dup_count > 0:
            dup_idx = df.index[dup_mask].tolist()
            result.issues.append(ValidationIssue(
                type="duplicate",
                severity="warning",
                message=f"存在 {dup_count} 行完全重复的数据",
                count=dup_count,
                indices=dup_idx
            ))

        # 时间戳重复
        if data.time_column:
            time_dup = df[data.time_column].duplicated(keep=False)
            time_dup_count = time_dup.sum()
            if time_dup_count > 0 and time_dup_count > dup_count:
                time_dup_idx = df.index[df[data.time_column].duplicated(keep=False)].tolist()
                result.issues.append(ValidationIssue(
                    type="duplicate",
                    severity="warning",
                    message=f"存在 {time_dup_count} 条记录具有重复时间戳",
                    count=time_dup_count,
                    indices=time_dup_idx,
                    details={"column": data.time_column}
                ))

    def _check_time_gaps(self, data: SensorData, result: ValidationResult):
        """检测时间间隙（缺测点）."""
        if not data.time_column:
            return

        df = data.df
        if len(df) < 2:
            return

        times = pd.to_datetime(df[data.time_column]).sort_values()
        intervals = times.diff().dropna()

        if len(intervals) == 0:
            return

        expected = self.config.expected_sampling_interval
        tolerance = self.config.missing_tolerance
        threshold = pd.Timedelta(seconds=expected * tolerance)

        gaps = intervals[intervals > threshold]
        if len(gaps) > 0:
            gap_indices = []
            gap_details = []
            for idx in gaps.index:
                pos = df.index.get_loc(idx)
                if pos > 0:
                    gap_indices.append(pos)
                gap_details.append({
                    "position": pos,
                    "gap_seconds": intervals[idx].total_seconds(),
                    "before": str(times.iloc[pos - 1]) if pos > 0 else "",
                    "after": str(times.iloc[pos])
                })

            total_missing = int(sum(g // pd.Timedelta(seconds=expected) for g in gaps)) - len(gaps)
            total_missing = max(total_missing, len(gaps))

            result.issues.append(ValidationIssue(
                type="time_gap",
                severity="warning",
                message=f"检测到 {len(gaps)} 处时间间隙，可能缺失约 {total_missing} 个数据点",
                count=total_missing,
                indices=gap_indices,
                details={
                    "gap_count": len(gaps),
                    "gaps": gap_details[:10],
                    "max_gap_seconds": max(g.total_seconds() for g in gaps),
                    "expected_interval": expected
                }
            ))

    def _check_thresholds(self, data: SensorData, result: ValidationResult):
        """阈值校验."""
        if not data.value_column:
            return

        df = data.df
        values = pd.to_numeric(df[data.value_column], errors='coerce')
        valid_values = values.dropna()

        if len(valid_values) == 0:
            return

        threshold = self.config.get_threshold(data.sensor_type)
        out_of_range = []

        if threshold.min_value > float('-inf'):
            below = values[values < threshold.min_value]
            if len(below) > 0:
                out_of_range.append({
                    "direction": "below",
                    "threshold": threshold.min_value,
                    "count": len(below),
                    "min_actual": float(below.min())
                })

        if threshold.max_value < float('inf'):
            above = values[values > threshold.max_value]
            if len(above) > 0:
                out_of_range.append({
                    "direction": "above",
                    "threshold": threshold.max_value,
                    "count": len(above),
                    "max_actual": float(above.max())
                })

        if out_of_range:
            total_oob = sum(o["count"] for o in out_of_range)
            oob_idx = df.index[(values < threshold.min_value) | (values > threshold.max_value)].tolist()
            result.issues.append(ValidationIssue(
                type="out_of_range",
                severity="warning",
                message=f"数值超出阈值范围 [{threshold.min_value}, {threshold.max_value}] {threshold.unit}",
                count=total_oob,
                indices=oob_idx,
                details={
                    "range": [threshold.min_value, threshold.max_value],
                    "unit": threshold.unit,
                    "cases": out_of_range
                }
            ))

        # 异常值检测（基于标准差）
        mean = valid_values.mean()
        std = valid_values.std()
        if std > 0:
            z_scores = np.abs((values - mean) / std)
            extreme = z_scores[z_scores > 5]
            if len(extreme) > 0:
                ext_idx = df.index[z_scores > 5].tolist()
                result.issues.append(ValidationIssue(
                    type="outlier",
                    severity="info",
                    message=f"检测到 {len(extreme)} 个极端异常值 (Z-score > 5)",
                    count=len(extreme),
                    indices=ext_idx,
                    details={"mean": float(mean), "std": float(std)}
                ))

    def _check_data_types(self, data: SensorData, result: ValidationResult):
        """数据类型验证."""
        if data.value_column:
            non_numeric = pd.to_numeric(data.df[data.value_column], errors='coerce').isna()
            non_numeric_count = non_numeric.sum()
            if non_numeric_count > 0 and non_numeric_count < len(data.df):
                nn_idx = data.df.index[non_numeric].tolist()
                result.issues.append(ValidationIssue(
                    type="invalid_type",
                    severity="error",
                    message=f"数值列 '{data.value_column}' 存在 {non_numeric_count} 个非数值",
                    count=non_numeric_count,
                    indices=nn_idx
                ))

    def _compute_statistics(self, data: SensorData, result: ValidationResult):
        """计算数据统计信息."""
        stats = {"row_count": data.row_count}

        if data.value_column:
            values = pd.to_numeric(data.df[data.value_column], errors='coerce').dropna()
            if len(values) > 0:
                stats.update({
                    "value_count": len(values),
                    "value_mean": float(values.mean()),
                    "value_median": float(values.median()),
                    "value_std": float(values.std()),
                    "value_min": float(values.min()),
                    "value_max": float(values.max()),
                    "value_q25": float(values.quantile(0.25)),
                    "value_q75": float(values.quantile(0.75)),
                })

        if data.time_column:
            times = pd.to_datetime(data.df[data.time_column]).dropna()
            if len(times) > 1:
                intervals = times.diff().dropna().dt.total_seconds()
                stats.update({
                    "time_start": str(times.min()),
                    "time_end": str(times.max()),
                    "duration_seconds": float((times.max() - times.min()).total_seconds()),
                    "interval_mean": float(intervals.mean()),
                    "interval_median": float(intervals.median()),
                    "interval_min": float(intervals.min()),
                    "interval_max": float(intervals.max()),
                    "sampling_rate_hz": float(1 / intervals.mean()) if intervals.mean() > 0 else 0,
                })

        result.statistics = stats


def convert_units(data: SensorData, target_unit: str,
                  config: Optional[AppConfig] = None) -> Tuple[SensorData, bool]:
    """单位转换."""
    config = config or AppConfig()
    if not data.value_column:
        return data, False

    threshold = config.get_threshold(data.sensor_type)
    current_unit = threshold.unit
    if not current_unit:
        return data, False

    converted_values = []
    success = True
    for val in pd.to_numeric(data.df[data.value_column], errors='coerce'):
        if pd.isna(val):
            converted_values.append(val)
            continue
        result = config.convert_unit(val, current_unit, target_unit)
        if result is None:
            success = False
            converted_values.append(val)
        else:
            converted_values.append(result)

    if success or any(v is not None for v in converted_values):
        new_df = data.df.copy()
        new_df[data.value_column] = converted_values
        new_data = SensorData(
            file_path=data.file_path,
            df=new_df,
            device_id=data.device_id,
            sensor_type=data.sensor_type,
            line=data.line,
            shift=data.shift,
            time_column=data.time_column,
            value_column=data.value_column,
            device_column=data.device_column,
            original_columns=data.original_columns
        )
        return new_data, success

    return data, False
