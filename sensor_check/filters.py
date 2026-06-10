"""数据过滤模块 - 设备号过滤、时间范围截取、条件筛选."""
from typing import List, Optional, Tuple, Union
from datetime import datetime
import pandas as pd

from .file_io import SensorData, SensorFile


def filter_by_device(files: List[SensorFile],
                    device_ids: Optional[Union[str, List[str]]] = None) -> List[SensorFile]:
    """按设备号过滤文件列表."""
    if not device_ids:
        return files

    if isinstance(device_ids, str):
        device_list = [d.strip() for d in device_ids.split(',') if d.strip()]
    else:
        device_list = [str(d).strip() for d in device_ids if str(d).strip()]

    if not device_list:
        return files

    result = []
    for sf in files:
        dev_id = (sf.device_id or '').upper()
        if any(d.upper() in dev_id or dev_id in d.upper() for d in device_list):
            result.append(sf)
    return result


def filter_by_sensor_type(files: List[SensorFile],
                         sensor_types: Optional[Union[str, List[str]]] = None) -> List[SensorFile]:
    """按传感器类型过滤."""
    if not sensor_types:
        return files

    if isinstance(sensor_types, str):
        type_list = [s.strip().lower() for s in sensor_types.split(',') if s.strip()]
    else:
        type_list = [str(s).strip().lower() for s in sensor_types if str(s).strip()]

    if not type_list:
        return files

    result = []
    for sf in files:
        st = (sf.sensor_type or '').lower()
        if any(t in st or st in t for t in type_list):
            result.append(sf)
    return result


def filter_by_line(files: List[SensorFile],
                  lines: Optional[Union[str, List[str]]] = None) -> List[SensorFile]:
    """按产线过滤."""
    if not lines:
        return files

    if isinstance(lines, str):
        line_list = [l.strip().upper() for l in lines.split(',') if l.strip()]
    else:
        line_list = [str(l).strip().upper() for l in lines if str(l).strip()]

    if not line_list:
        return files

    result = []
    for sf in files:
        ln = (sf.line or '').upper()
        if any(l in ln or ln in l for l in line_list):
            result.append(sf)
    return result


def filter_by_shift(files: List[SensorFile],
                   shifts: Optional[Union[str, List[str]]] = None) -> List[SensorFile]:
    """按班次过滤."""
    if not shifts:
        return files

    if isinstance(shifts, str):
        shift_list = [s.strip().lower() for s in shifts.split(',') if s.strip()]
    else:
        shift_list = [str(s).strip().lower() for s in shifts if str(s).strip()]

    if not shift_list:
        return files

    result = []
    for sf in files:
        sh = (sf.shift or '').lower()
        if any(s in sh or sh in s for s in shift_list):
            result.append(sf)
    return result


def filter_by_date_range(files: List[SensorFile],
                        start_date: Optional[str] = None,
                        end_date: Optional[str] = None) -> List[SensorFile]:
    """按日期范围过滤文件列表（基于文件名中的日期信息）."""
    if not start_date and not end_date:
        return files

    start_dt = _parse_date(start_date) if start_date else None
    end_dt = _parse_date(end_date, end_of_day=True) if end_date else None

    result = []
    for sf in files:
        file_date = None
        date_str = sf.metadata.get('date', '') if sf.metadata else ''
        if date_str:
            file_date = _parse_date(date_str)

        # 如果文件名中没有日期，则暂时保留（数据加载后再过滤）
        if file_date is None:
            result.append(sf)
            continue

        if start_dt and file_date < start_dt:
            continue
        if end_dt and file_date > end_dt:
            continue
        result.append(sf)
    return result


def trim_time_range(data: SensorData,
                    start_time: Optional[str] = None,
                    end_time: Optional[str] = None) -> SensorData:
    """按时间范围截取数据."""
    if not data.time_column:
        return data

    start_dt = _parse_datetime(start_time) if start_time else None
    end_dt = _parse_datetime(end_time) if end_time else None

    if not start_dt and not end_dt:
        return data

    df = data.df.copy()
    times = pd.to_datetime(df[data.time_column])

    if start_dt:
        df = df[times >= start_dt]
        times = times[times >= start_dt]
    if end_dt:
        df = df[times <= end_dt]

    df = df.reset_index(drop=True)

    return SensorData(
        file_path=data.file_path,
        df=df,
        device_id=data.device_id,
        sensor_type=data.sensor_type,
        line=data.line,
        shift=data.shift,
        time_column=data.time_column,
        value_column=data.value_column,
        device_column=data.device_column,
        original_columns=data.original_columns
    )


def _parse_date(date_str: str, end_of_day: bool = False) -> Optional[datetime]:
    """解析日期字符串，支持多种格式."""
    date_str = str(date_str).strip()
    formats = [
        '%Y-%m-%d', '%Y/%m/%d', '%Y.%m.%d',
        '%Y%m%d', '%d-%m-%Y', '%d/%m/%Y',
        '%m-%d-%Y', '%m/%d/%Y',
    ]
    for fmt in formats:
        try:
            dt = datetime.strptime(date_str, fmt)
            if end_of_day:
                dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
            return dt
        except ValueError:
            continue
    return None


def _parse_datetime(dt_str: str) -> Optional[datetime]:
    """解析日期时间字符串."""
    dt_str = str(dt_str).strip()
    formats = [
        '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S',
        '%Y/%m/%d %H:%M:%S', '%Y/%m/%d %H:%M',
        '%Y-%m-%d', '%Y%m%d%H%M%S', '%Y%m%d',
    ]
    for fmt in formats:
        try:
            return datetime.strptime(dt_str, fmt)
        except ValueError:
            continue
    return _parse_date(dt_str)


def drop_invalid_rows(data: SensorData) -> SensorData:
    """移除无效行（空时间戳、空数值）."""
    df = data.df.copy()
    original_len = len(df)

    if data.time_column:
        df = df.dropna(subset=[data.time_column])
    if data.value_column:
        df[data.value_column] = pd.to_numeric(df[data.value_column], errors='coerce')
        df = df.dropna(subset=[data.value_column])

    df = df.reset_index(drop=True)

    return SensorData(
        file_path=data.file_path,
        df=df,
        device_id=data.device_id,
        sensor_type=data.sensor_type,
        line=data.line,
        shift=data.shift,
        time_column=data.time_column,
        value_column=data.value_column,
        device_column=data.device_column,
        original_columns=data.original_columns
    )


def drop_duplicates(data: SensorData, keep: str = 'first') -> SensorData:
    """移除重复行."""
    df = data.df.copy()

    if data.time_column:
        df = df.drop_duplicates(subset=[data.time_column], keep=keep)
    else:
        df = df.drop_duplicates(keep=keep)

    df = df.reset_index(drop=True)

    return SensorData(
        file_path=data.file_path,
        df=df,
        device_id=data.device_id,
        sensor_type=data.sensor_type,
        line=data.line,
        shift=data.shift,
        time_column=data.time_column,
        value_column=data.value_column,
        device_column=data.device_column,
        original_columns=data.original_columns
    )


def apply_value_filter(data: SensorData,
                      min_value: Optional[float] = None,
                      max_value: Optional[float] = None) -> SensorData:
    """按数值范围过滤."""
    if not data.value_column or (min_value is None and max_value is None):
        return data

    df = data.df.copy()
    values = pd.to_numeric(df[data.value_column], errors='coerce')

    if min_value is not None:
        df = df[values >= min_value]
        values = values[values >= min_value]
    if max_value is not None:
        df = df[values <= max_value]

    df = df.reset_index(drop=True)

    return SensorData(
        file_path=data.file_path,
        df=df,
        device_id=data.device_id,
        sensor_type=data.sensor_type,
        line=data.line,
        shift=data.shift,
        time_column=data.time_column,
        value_column=data.value_column,
        device_column=data.device_column,
        original_columns=data.original_columns
    )
