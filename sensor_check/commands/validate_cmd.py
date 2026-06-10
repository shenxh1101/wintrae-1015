"""validate 命令 - 数据质量验证：缺测点、重复、单位转换、阈值校验."""
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
import os
import json

import click
import pandas as pd

from ..config import AppConfig
from ..file_io import (
    scan_directory, load_sensor_file, save_sensor_data,
    SensorFile, SensorData
)
from ..filters import (
    filter_by_device, filter_by_sensor_type, filter_by_line,
    filter_by_shift, filter_by_date_range, trim_time_range,
    drop_invalid_rows, drop_duplicates, apply_value_filter
)
from ..validator import DataValidator, ValidationResult, convert_units
from ..progress import ProgressBar, TaskLogger


@dataclass
class ValidateSummary:
    """验证汇总结果."""
    total_files: int = 0
    validated_files: int = 0
    failed_files: int = 0
    files_with_errors: int = 0
    files_with_warnings: int = 0
    clean_files: int = 0
    total_rows: int = 0
    valid_rows: int = 0
    total_issues: int = 0
    issue_by_type: Dict[str, int] = field(default_factory=dict)
    issue_by_severity: Dict[str, int] = field(default_factory=dict)
    results: List[Dict[str, Any]] = field(default_factory=list)
    file_results: List[ValidationResult] = field(default_factory=list)

    @property
    def completeness_pct(self) -> float:
        return self.valid_rows / max(self.total_rows, 1) * 100


def validate_command(
    source: str,
    recursive: bool = True,
    device_id: Optional[str] = None,
    sensor_type: Optional[str] = None,
    line: Optional[str] = None,
    shift: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    convert_unit: Optional[str] = None,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
    fix_issues: bool = False,
    output_dir: Optional[str] = None,
    report_output: Optional[str] = None,
    output_format: str = "table",
    config_path: Optional[str] = None,
    quiet: bool = False,
    verbosity: int = 1
) -> ValidateSummary:
    """执行数据验证操作."""
    logger = TaskLogger(0 if quiet else verbosity)
    config = AppConfig.load(config_path)
    validator = DataValidator(config)
    summary = ValidateSummary()

    # 1. 获取待验证文件列表
    if os.path.isfile(source):
        files = [_file_to_sensorfile(source)]
    elif os.path.isdir(source):
        files = scan_directory(source, config, recursive=recursive)
        files = _apply_filters(files, device_id, sensor_type, line, shift, None, None)
    else:
        logger.error(f"路径不存在: {source}")
        raise click.BadParameter(f"路径不存在: {source}")

    summary.total_files = len(files)
    if len(files) == 0:
        logger.warning("未找到任何待验证的文件")
        return summary

    logger.info(f"开始验证 {len(files)} 个文件...")

    # 2. 逐个验证
    with ProgressBar(len(files), "验证中", "文件", quiet=quiet) as pb:
        for sf in files:
            pb.set_description(f"验证: {sf.filename[:30]}")
            try:
                # 加载数据
                data = load_sensor_file(sf.path, config)
                if data is None:
                    summary.failed_files += 1
                    pb.update(1, "加载失败")
                    continue

                # 应用时间范围截取
                if start_time or end_time:
                    data = trim_time_range(data, start_time, end_time)

                # 单位转换
                if convert_unit:
                    data, conv_ok = convert_units(data, convert_unit, config)
                    if not conv_ok:
                        logger.warning(f"{sf.filename}: 单位转换部分失败")

                # 应用数值范围过滤（仅在fix时生效）
                if fix_issues and (min_value is not None or max_value is not None):
                    data = apply_value_filter(data, min_value, max_value)

                # 修复问题
                if fix_issues:
                    data = drop_invalid_rows(data)
                    data = drop_duplicates(data)

                # 执行验证
                result = validator.validate(data)
                result.device_id = data.device_id or sf.device_id or result.device_id
                result.sensor_type = data.sensor_type or sf.sensor_type or result.sensor_type

                summary.validated_files += 1
                summary.total_rows += result.total_rows
                summary.valid_rows += result.valid_rows
                summary.total_issues += result.total_issues

                if result.has_errors:
                    summary.files_with_errors += 1
                elif result.has_warnings:
                    summary.files_with_warnings += 1
                else:
                    summary.clean_files += 1

                for issue in result.issues:
                    summary.issue_by_type[issue.type] = summary.issue_by_type.get(issue.type, 0) + issue.count
                    summary.issue_by_severity[issue.severity] = summary.issue_by_severity.get(issue.severity, 0) + issue.count

                summary.file_results.append(result)
                summary.results.append(result.summary())

                # 保存修复后的数据
                if fix_issues and output_dir:
                    out_path = os.path.join(output_dir, sf.filename)
                    save_sensor_data(data, out_path)

                status = "通过" if not result.has_errors else ("有警告" if result.has_warnings else "错误")
                pb.update(1, f"{status} - {result.total_issues}问题")

            except Exception as e:
                summary.failed_files += 1
                logger.error(f"{sf.filename}: 验证失败 - {e}")
                pb.update(1, "异常")

    # 3. 输出结果
    _print_validate_summary(summary, logger, verbosity)

    if report_output:
        _save_validate_report(summary, report_output, output_format, logger)
        logger.success(f"验证报告已保存到: {report_output}")

    if fix_issues and output_dir:
        logger.success(f"修复后的数据已保存到: {output_dir}")

    return summary


def _file_to_sensorfile(path: str) -> SensorFile:
    """将单文件转换为SensorFile."""
    from ..file_io import extract_metadata_from_filename, detect_file_format
    import os
    stat = os.stat(path)
    fname = os.path.basename(path)
    meta = extract_metadata_from_filename(fname)
    return SensorFile(
        path=path,
        filename=fname,
        device_id=meta['device_id'],
        sensor_type=meta['sensor_type'],
        line=meta['line'],
        shift=meta['shift'],
        file_size=stat.st_size,
        format=detect_file_format(path),
        metadata=meta
    )


def _apply_filters(files: List[SensorFile], device_id, sensor_type, line, shift,
                   start_date, end_date) -> List[SensorFile]:
    """应用所有过滤器."""
    from ..filters import (
        filter_by_device, filter_by_sensor_type, filter_by_line,
        filter_by_shift, filter_by_date_range
    )
    filtered = files
    if device_id:
        filtered = filter_by_device(filtered, device_id)
    if sensor_type:
        filtered = filter_by_sensor_type(filtered, sensor_type)
    if line:
        filtered = filter_by_line(filtered, line)
    if shift:
        filtered = filter_by_shift(filtered, shift)
    if start_date or end_date:
        filtered = filter_by_date_range(filtered, start_date, end_date)
    return filtered


def _print_validate_summary(summary: ValidateSummary, logger: TaskLogger, verbosity: int):
    """打印验证汇总."""
    sep = "=" * 60

    logger.info("")
    logger.info(sep)
    logger.info("数据质量验证报告")
    logger.info(sep)
    logger.info(f"文件统计:")
    logger.info(f"  总文件数        : {summary.total_files}")
    logger.info(f"  成功验证        : {summary.validated_files}")
    logger.info(f"  验证失败        : {summary.failed_files}")
    logger.info(f"  有错误的文件    : {summary.files_with_errors}")
    logger.info(f"  有警告的文件    : {summary.files_with_warnings}")
    logger.info(f"  干净无问题      : {summary.clean_files}")
    logger.info("")
    logger.info(f"数据统计:")
    logger.info(f"  总数据行数      : {summary.total_rows:,}")
    logger.info(f"  有效数据行数    : {summary.valid_rows:,}")
    logger.info(f"  数据完整度      : {summary.completeness_pct:.2f}%")
    logger.info(f"  问题总数        : {summary.total_issues:,}")
    logger.info("")

    if summary.issue_by_severity:
        logger.info("问题按严重程度分布:")
        labels = {"error": "错误", "warning": "警告", "info": "信息"}
        for sev, count in sorted(summary.issue_by_severity.items(), reverse=True):
            logger.info(f"  {labels.get(sev, sev):8s}: {count:,}")
        logger.info("")

    if summary.issue_by_type:
        logger.info("问题按类型分布 (Top 10):")
        type_labels = {
            "missing": "缺失值",
            "duplicate": "重复数据",
            "time_gap": "时间间隙/缺测点",
            "out_of_range": "超阈值",
            "outlier": "极端异常值",
            "invalid_type": "类型错误",
            "structure": "结构问题",
            "empty_file": "空文件",
        }
        sorted_types = sorted(summary.issue_by_type.items(), key=lambda x: -x[1])[:10]
        for itype, count in sorted_types:
            logger.info(f"  {type_labels.get(itype, itype):16s}: {count:,}")
        logger.info("")

    # 详细的文件问题列表
    if verbosity >= 2 and summary.file_results:
        logger.info("--- 文件详情 ---")
        for i, result in enumerate(summary.file_results[:50]):
            status = "✗" if result.has_errors else ("⚠" if result.has_warnings else "✓")
            name = os.path.basename(result.file_path)
            logger.info(f"  {status} {name} - {result.total_issues}个问题, 完整度{result.summary()['completeness']:.1f}%")
            if verbosity >= 3:
                for issue in result.issues:
                    logger.info(f"      - {issue}")

    logger.info(sep)

    # 总体评价
    if summary.total_files == 0:
        return
    quality_score = summary.completeness_pct - (summary.files_with_errors / summary.total_files * 50)
    if quality_score >= 95:
        level = "优秀"
    elif quality_score >= 85:
        level = "良好"
    elif quality_score >= 70:
        level = "一般"
    else:
        level = "较差"
    logger.info(f"总体数据质量评级: {level} ({quality_score:.1f}分)")
    logger.info(sep)


def _save_validate_report(summary: ValidateSummary, output_path: str, fmt: str, logger: TaskLogger):
    """保存验证报告."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    ext = os.path.splitext(output_path)[1].lower()
    fmt = fmt.lower()

    report_data = {
        "report_type": "validation",
        "generated_at": pd.Timestamp.now().isoformat(),
        "summary": {
            "total_files": summary.total_files,
            "validated_files": summary.validated_files,
            "failed_files": summary.failed_files,
            "files_with_errors": summary.files_with_errors,
            "files_with_warnings": summary.files_with_warnings,
            "clean_files": summary.clean_files,
            "total_rows": summary.total_rows,
            "valid_rows": summary.valid_rows,
            "completeness_pct": round(summary.completeness_pct, 2),
            "total_issues": summary.total_issues,
            "issue_by_type": summary.issue_by_type,
            "issue_by_severity": summary.issue_by_severity,
        },
        "details": summary.results
    }

    if ext == '.json' or fmt == 'json':
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(report_data, f, ensure_ascii=False, indent=2)
    elif ext in ('.csv', '.xlsx', '.xls') or fmt in ('csv', 'excel'):
        df = pd.DataFrame(summary.results)
        if ext in ('.xlsx', '.xls'):
            with pd.ExcelWriter(output_path) as writer:
                df.to_excel(writer, sheet_name='文件详情', index=False)
                summary_df = pd.DataFrame([report_data["summary"]])
                summary_df.to_excel(writer, sheet_name='汇总', index=False)
        else:
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
    else:
        # 文本格式
        with open(output_path, 'w', encoding='utf-8') as f:
            s = report_data["summary"]
            f.write("===== 数据质量验证报告 =====\n\n")
            f.write(f"文件数: {s['total_files']}\n")
            f.write(f"通过验证: {s['validated_files']}\n")
            f.write(f"失败: {s['failed_files']}\n")
            f.write(f"数据完整度: {s['completeness_pct']:.2f}%\n")
            f.write(f"问题总数: {s['total_issues']}\n\n")
            f.write("--- 问题分布 ---\n")
            for k, v in s['issue_by_type'].items():
                f.write(f"  {k}: {v}\n")
            f.write("\n--- 文件详情 ---\n")
            for r in summary.results:
                f.write(f"\n{r['file_path']}\n")
                f.write(f"  完整度: {r['completeness']:.1f}%, 行数: {r['total_rows']}\n")
                f.write(f"  问题类型: {', '.join(r['issue_types'])}\n")


@click.command(name="validate")
@click.argument('source', type=click.Path(exists=True))
@click.option('--no-recursive', is_flag=True, default=False, help='不递归子目录')
@click.option('-d', '--device-id', 'device_id', default=None, help='按设备号过滤')
@click.option('-s', '--sensor-type', 'sensor_type', default=None, help='按传感器类型过滤')
@click.option('-l', '--line', 'line', default=None, help='按产线过滤')
@click.option('-S', '--shift', 'shift', default=None, help='按班次过滤')
@click.option('--start-time', 'start_time', default=None, help='起始时间 (YYYY-MM-DD HH:MM:SS)')
@click.option('--end-time', 'end_time', default=None, help='结束时间')
@click.option('--convert-unit', 'convert_unit', default=None,
              help='目标单位 (如 °F, bar, MPa 等)，自动转换数据')
@click.option('--min-value', 'min_value', type=float, default=None, help='最小值过滤 (配合 --fix 使用)')
@click.option('--max-value', 'max_value', type=float, default=None, help='最大值过滤 (配合 --fix 使用)')
@click.option('--fix', 'fix_issues', is_flag=True, default=False, help='自动修复可修复的问题 (去重、去空)')
@click.option('--output-dir', 'output_dir', default=None, help='修复后数据的输出目录')
@click.option('-r', '--report', 'report_output', default=None, help='验证报告输出路径')
@click.option('--output-format', 'output_format', default='table',
              type=click.Choice(['table', 'json', 'csv', 'excel']), help='报告格式')
@click.option('-c', '--config', 'config_path', default=None, help='配置文件路径')
@click.option('-q', '--quiet', is_flag=True, default=False, help='安静模式')
@click.option('-v', '--verbose', 'verbosity', count=True, help='详细输出，可重复使用')
def validate_cli(source, no_recursive, device_id, sensor_type, line, shift,
                 start_time, end_time, convert_unit, min_value, max_value,
                 fix_issues, output_dir, report_output, output_format,
                 config_path, quiet, verbosity):
    """验证传感器采集文件的数据质量."""
    validate_command(
        source=source,
        recursive=not no_recursive,
        device_id=device_id,
        sensor_type=sensor_type,
        line=line,
        shift=shift,
        start_time=start_time,
        end_time=end_time,
        convert_unit=convert_unit,
        min_value=min_value,
        max_value=max_value,
        fix_issues=fix_issues,
        output_dir=output_dir,
        report_output=report_output,
        output_format=output_format,
        config_path=config_path,
        quiet=quiet,
        verbosity=verbosity + 1
    )
