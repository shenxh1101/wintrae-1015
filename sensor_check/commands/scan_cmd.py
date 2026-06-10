"""scan 命令 - 目录扫描、文件发现和信息汇总."""
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict
import os
import json
import csv
from datetime import datetime

import click
import pandas as pd

from ..config import AppConfig
from ..file_io import scan_directory, load_sensor_file, SensorFile
from ..filters import (
    filter_by_device, filter_by_sensor_type, filter_by_line,
    filter_by_shift, filter_by_date_range
)
from ..progress import ProgressBar, TaskLogger


@dataclass
class ScanResult:
    """扫描结果."""
    directory: str
    total_files: int = 0
    filtered_files: int = 0
    total_size_bytes: int = 0
    file_summary: List[Dict[str, Any]] = field(default_factory=list)
    device_counts: Dict[str, int] = field(default_factory=dict)
    sensor_type_counts: Dict[str, int] = field(default_factory=dict)
    line_counts: Dict[str, int] = field(default_factory=dict)
    shift_counts: Dict[str, int] = field(default_factory=dict)
    format_counts: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "directory": self.directory,
            "scan_time": datetime.now().isoformat(),
            "total_files": self.total_files,
            "filtered_files": self.filtered_files,
            "total_size_mb": round(self.total_size_bytes / (1024 * 1024), 2),
            "device_counts": self.device_counts,
            "sensor_type_counts": self.sensor_type_counts,
            "line_counts": self.line_counts,
            "shift_counts": self.shift_counts,
            "format_counts": self.format_counts,
            "file_count": len(self.file_summary),
            "files": self.file_summary[:50],  # 最多保存50个详情
            "errors": self.errors
        }


def scan_command(
    directory: str,
    recursive: bool = True,
    device_id: Optional[str] = None,
    sensor_type: Optional[str] = None,
    line: Optional[str] = None,
    shift: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    output: Optional[str] = None,
    output_format: str = "table",
    with_details: bool = False,
    config_path: Optional[str] = None,
    quiet: bool = False,
    verbosity: int = 1
) -> ScanResult:
    """执行扫描操作."""
    logger = TaskLogger(0 if quiet else verbosity)
    config = AppConfig.load(config_path)

    if not os.path.isdir(directory):
        msg = f"目录不存在: {directory}"
        logger.error(msg)
        raise click.BadParameter(msg)

    logger.info(f"开始扫描目录: {directory}")
    if not recursive:
        logger.info("(不递归子目录)")

    # 1. 扫描目录
    all_files = scan_directory(directory, config, recursive=recursive)
    result = ScanResult(directory=directory, total_files=len(all_files))
    result.total_size_bytes = sum(f.file_size for f in all_files)

    logger.info(f"发现 {len(all_files)} 个支持的文件，总大小: {result.total_size_bytes / 1024 / 1024:.2f} MB")

    # 2. 应用过滤器
    filtered = all_files
    if device_id:
        filtered = filter_by_device(filtered, device_id)
        logger.info(f"按设备号过滤后: {len(filtered)} 个文件")
    if sensor_type:
        filtered = filter_by_sensor_type(filtered, sensor_type)
        logger.info(f"按传感器类型过滤后: {len(filtered)} 个文件")
    if line:
        filtered = filter_by_line(filtered, line)
        logger.info(f"按产线过滤后: {len(filtered)} 个文件")
    if shift:
        filtered = filter_by_shift(filtered, shift)
        logger.info(f"按班次过滤后: {len(filtered)} 个文件")
    if start_date or end_date:
        filtered = filter_by_date_range(filtered, start_date, end_date)
        logger.info(f"按日期范围过滤后: {len(filtered)} 个文件")

    result.filtered_files = len(filtered)

    # 3. 统计汇总
    result.device_counts = _count_attr(filtered, 'device_id')
    result.sensor_type_counts = _count_attr(filtered, 'sensor_type')
    result.line_counts = _count_attr(filtered, 'line')
    result.shift_counts = _count_attr(filtered, 'shift')
    result.format_counts = _count_attr(filtered, 'format')

    # 4. 详细信息（可选加载文件内容）
    if with_details and len(filtered) > 0:
        logger.info(f"正在加载 {len(filtered)} 个文件的详细信息...")
        with ProgressBar(len(filtered), "加载详情", "文件", quiet=quiet) as pb:
            for sf in filtered:
                try:
                    data = load_sensor_file(sf.path, config)
                    if data:
                        sf.row_count = data.row_count
                        sf.time_range = data.time_range
                        if data.device_id and not sf.device_id:
                            sf.device_id = data.device_id
                        if data.sensor_type and not sf.sensor_type:
                            sf.sensor_type = data.sensor_type
                except Exception as e:
                    result.errors.append(f"{sf.filename}: {str(e)}")
                pb.update(1, sf.filename)

    # 5. 构建文件摘要
    for sf in filtered:
        file_info = {
            "filename": sf.filename,
            "path": sf.path,
            "device_id": sf.device_id or "未知",
            "sensor_type": sf.sensor_type or "未知",
            "line": sf.line or "未知",
            "shift": sf.shift or "未知",
            "size_kb": round(sf.file_size / 1024, 2),
            "format": sf.format,
            "rows": sf.row_count,
        }
        if sf.time_range:
            file_info["time_start"] = str(sf.time_start)
            file_info["time_end"] = str(sf.time_end)
        result.file_summary.append(file_info)

    # 6. 输出结果
    _print_scan_result(result, logger, output_format)

    if output:
        _save_scan_result(result, output, output_format)
        logger.success(f"扫描结果已保存到: {output}")

    return result


def _count_attr(files: List[SensorFile], attr: str) -> Dict[str, int]:
    """统计属性分布."""
    counts: Dict[str, int] = {}
    for f in files:
        val = getattr(f, attr) or "未知"
        counts[val] = counts.get(val, 0) + 1
    return dict(sorted(counts.items(), key=lambda x: -x[1]))


def _print_scan_result(result: ScanResult, logger: TaskLogger, fmt: str):
    """打印扫描结果."""
    sep = "=" * 60

    logger.info("")
    logger.info(sep)
    logger.info("扫描结果汇总")
    logger.info(sep)
    logger.info(f"扫描目录    : {result.directory}")
    logger.info(f"总文件数    : {result.total_files}")
    logger.info(f"过滤后文件  : {result.filtered_files}")
    logger.info(f"总大小      : {result.total_size_bytes / 1024 / 1024:.2f} MB")
    logger.info("")

    if result.device_counts:
        logger.info("--- 按设备号分布 ---")
        for dev, cnt in list(result.device_counts.items())[:10]:
            logger.info(f"  {dev:20s}: {cnt} 个文件")

    if result.sensor_type_counts:
        logger.info("--- 按传感器类型分布 ---")
        for st, cnt in list(result.sensor_type_counts.items())[:10]:
            logger.info(f"  {st:20s}: {cnt} 个文件")

    if result.line_counts:
        logger.info("--- 按产线分布 ---")
        for ln, cnt in result.line_counts.items():
            logger.info(f"  {ln:20s}: {cnt} 个文件")

    if result.shift_counts:
        logger.info("--- 按班次分布 ---")
        for sh, cnt in result.shift_counts.items():
            logger.info(f"  {sh:20s}: {cnt} 个文件")

    logger.info("--- 按文件格式分布 ---")
    for fmt_name, cnt in result.format_counts.items():
        logger.info(f"  {fmt_name:20s}: {cnt} 个文件")

    if result.file_summary and fmt != "json":
        logger.info("")
        logger.info(f"--- 文件列表 (前{min(20, len(result.file_summary))}个) ---")
        for i, fi in enumerate(result.file_summary[:20]):
            rows = f"{fi['rows']}行" if fi['rows'] else ""
            logger.info(f"  {i+1:3d}. {fi['filename']} [{fi['size_kb']:.1f}KB] {fi['device_id']} {fi['sensor_type']} {rows}")

    if result.errors:
        logger.warning(f"遇到 {len(result.errors)} 个错误:")
        for err in result.errors[:5]:
            logger.warning(f"  - {err}")

    logger.info(sep)


def _save_scan_result(result: ScanResult, output_path: str, fmt: str):
    """保存扫描结果."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    fmt_lower = fmt.lower()
    ext = os.path.splitext(output_path)[1].lower()

    if ext == '.json' or fmt_lower == 'json':
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)
    elif ext in ('.csv', '.xlsx', '.xls') or fmt_lower in ('csv', 'excel'):
        df = pd.DataFrame(result.file_summary)
        if ext in ('.xlsx', '.xls'):
            df.to_excel(output_path, index=False)
        else:
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
    else:
        # 默认文本格式
        with open(output_path, 'w', encoding='utf-8') as f:
            d = result.to_dict()
            for key, value in d.items():
                if key != 'files':
                    f.write(f"{key}: {value}\n")
            f.write("\n--- Files ---\n")
            for fi in result.file_summary:
                f.write(f"{fi['path']}\n")
                for k, v in fi.items():
                    if k != 'path':
                        f.write(f"  {k}: {v}\n")


@click.command(name="scan")
@click.argument('directory', type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option('--no-recursive', is_flag=True, default=False, help='不递归子目录')
@click.option('-d', '--device-id', 'device_id', default=None, help='按设备号过滤，逗号分隔多个')
@click.option('-s', '--sensor-type', 'sensor_type', default=None, help='按传感器类型过滤，逗号分隔')
@click.option('-l', '--line', 'line', default=None, help='按产线过滤，逗号分隔')
@click.option('-S', '--shift', 'shift', default=None, help='按班次过滤，逗号分隔')
@click.option('--start-date', 'start_date', default=None, help='起始日期 (YYYY-MM-DD)')
@click.option('--end-date', 'end_date', default=None, help='结束日期 (YYYY-MM-DD)')
@click.option('-o', '--output', 'output', default=None, help='输出文件路径')
@click.option('--output-format', 'output_format', default='table',
              type=click.Choice(['table', 'json', 'csv', 'excel']), help='输出格式')
@click.option('--details', 'with_details', is_flag=True, default=False, help='加载文件详细信息（较慢）')
@click.option('-c', '--config', 'config_path', default=None, help='配置文件路径')
@click.option('-q', '--quiet', is_flag=True, default=False, help='安静模式')
@click.option('-v', '--verbose', 'verbosity', count=True, help='详细输出，可重复使用')
def scan_cli(directory, no_recursive, device_id, sensor_type, line, shift,
             start_date, end_date, output, output_format, with_details,
             config_path, quiet, verbosity):
    """扫描目录中的传感器采集文件."""
    scan_command(
        directory=directory,
        recursive=not no_recursive,
        device_id=device_id,
        sensor_type=sensor_type,
        line=line,
        shift=shift,
        start_date=start_date,
        end_date=end_date,
        output=output,
        output_format=output_format,
        with_details=with_details,
        config_path=config_path,
        quiet=quiet,
        verbosity=verbosity + 1
    )
