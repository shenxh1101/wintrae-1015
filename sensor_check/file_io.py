"""文件I/O模块 - 支持多种传感器数据文件格式读写."""
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass, field
import os
import csv
import json
from datetime import datetime
import pandas as pd
import numpy as np

from .config import AppConfig


@dataclass
class SensorFile:
    """传感器文件信息."""
    path: str
    filename: str
    device_id: str = ""
    sensor_type: str = ""
    line: str = ""  # 产线
    shift: str = ""  # 班次
    file_size: int = 0
    row_count: int = 0
    time_range: Optional[Tuple[datetime, datetime]] = None
    format: str = "csv"
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def time_start(self) -> Optional[datetime]:
        return self.time_range[0] if self.time_range else None

    @property
    def time_end(self) -> Optional[datetime]:
        return self.time_range[1] if self.time_range else None


@dataclass
class SensorData:
    """传感器数据容器."""
    file_path: str
    df: pd.DataFrame
    device_id: str = ""
    sensor_type: str = ""
    line: str = ""
    shift: str = ""
    time_column: str = ""
    value_column: str = ""
    device_column: str = ""
    original_columns: List[str] = field(default_factory=list)

    @property
    def row_count(self) -> int:
        return len(self.df)

    @property
    def time_range(self) -> Optional[Tuple[datetime, datetime]]:
        if self.time_column and self.time_column in self.df.columns:
            ts = pd.to_datetime(self.df[self.time_column])
            return (ts.min(), ts.max())
        return None


def detect_file_format(filepath: str) -> str:
    """检测文件格式."""
    ext = os.path.splitext(filepath)[1].lower()
    format_map = {
        '.csv': 'csv',
        '.xlsx': 'xlsx',
        '.xls': 'xls',
        '.json': 'json',
        '.txt': 'txt',
    }
    return format_map.get(ext, 'csv')


def extract_metadata_from_filename(filename: str) -> Dict[str, str]:
    """从文件名中提取元数据 (产线、班次、设备号等).
    
    支持的命名模式:
    - LINE_A_Shift1_DEVICE001_temperature_20240101.csv
    - DEVICE001_20240101_120000.csv
    - LINE-A_SHIFT-2_SENSOR-TEMP_20240101-120000.xlsx
    """
    result = {
        'line': '',
        'shift': '',
        'device_id': '',
        'sensor_type': '',
        'date': ''
    }
    name = os.path.splitext(filename)[0]
    
    # 尝试常见分隔符
    for sep in ['_', '-', '.', ' ']:
        if sep in name:
            parts = name.split(sep)
            break
    else:
        parts = [name]
    
    # 日期模式匹配 YYYYMMDD
    import re
    date_pattern = re.compile(r'20\d{6}')
    for i, part in enumerate(parts):
        part_upper = part.upper()
        part_lower = part.lower()
        
        # 产线识别
        if part_lower.startswith('line') or part_lower.startswith('产线'):
            result['line'] = part
        elif len(part) == 1 and part.isalpha() and i < 3:
            if not result['line']:
                result['line'] = f'LINE_{part}'
        
        # 班次识别
        if part_lower.startswith('shift') or part_lower.startswith('班'):
            result['shift'] = part
        elif (part.isdigit() and len(part) == 1 and 1 <= int(part) <= 4):
            if not result['shift'] and i < 4:
                result['shift'] = f'Shift{part}'
        
        # 设备号识别 DEVxxxx / DEVICExxxx / SENSORxxxx
        if re.match(r'(DEV|DEVICE|SENSOR|EQ|EQUIP)\d+', part_upper):
            result['device_id'] = part
        elif re.match(r'[A-Z]{2,4}\d{3,6}', part):
            if not result['device_id']:
                result['device_id'] = part
        
        # 传感器类型
        known_sensors = ['temperature', 'temp', 'pressure', 'humidity', 'vibration',
                        'current', 'voltage', 'flow', 'rpm', 'force', 'level',
                        '温度', '压力', '湿度', '振动', '电流', '电压', '流量', '转速']
        for sensor in known_sensors:
            if sensor in part_lower or sensor in part:
                result['sensor_type'] = sensor
                break
        
        # 日期
        date_match = date_pattern.search(part)
        if date_match:
            result['date'] = date_match.group()
    
    return result


def find_column(df: pd.DataFrame, candidates: List[str]) -> str:
    """从候选列名中查找实际存在的列."""
    columns_lower = {c.lower().strip(): c for c in df.columns}
    for cand in candidates:
        cand_lower = cand.lower().strip()
        if cand_lower in columns_lower:
            return columns_lower[cand_lower]
    return ""


def load_sensor_file(filepath: str, config: Optional[AppConfig] = None,
                     encoding: str = 'utf-8') -> Optional[SensorData]:
    """加载传感器数据文件."""
    config = config or AppConfig()
    if not os.path.exists(filepath):
        return None
    
    try:
        fmt = detect_file_format(filepath)
        df = None
        
        if fmt == 'csv' or fmt == 'txt':
            # 尝试自动检测分隔符
            try:
                sniffer = csv.Sniffer()
                with open(filepath, 'r', encoding=encoding, errors='ignore') as f:
                    sample = f.read(8192)
                    delimiter = sniffer.sniff(sample).delimiter
            except:
                delimiter = ','
            
            df = pd.read_csv(filepath, delimiter=delimiter, encoding=encoding,
                           encoding_errors='ignore', low_memory=False)
        elif fmt in ('xlsx', 'xls'):
            # 过滤 Excel 临时文件 (~$ 开头)
            if os.path.basename(filepath).startswith('~$'):
                return None
            # 明确指定 engine，避免格式自动检测失败
            try:
                if fmt == 'xlsx':
                    df = pd.read_excel(filepath, engine='openpyxl')
                else:
                    df = pd.read_excel(filepath)
            except Exception:
                # 回退尝试
                df = pd.read_excel(filepath, engine='openpyxl')
        elif fmt == 'json':
            try:
                df = pd.read_json(filepath)
            except:
                with open(filepath, 'r', encoding=encoding) as f:
                    data = json.load(f)
                if isinstance(data, list):
                    df = pd.DataFrame(data)
                elif isinstance(data, dict) and 'data' in data:
                    df = pd.DataFrame(data['data'])
                else:
                    df = pd.DataFrame([data])
        else:
            df = pd.read_csv(filepath, encoding=encoding, encoding_errors='ignore')
        
        if df is None or df.empty:
            return None
        
        # 识别关键列
        time_col = find_column(df, config.time_column_candidates)
        value_col = find_column(df, config.value_column_candidates)
        device_col = find_column(df, config.device_column_candidates)
        
        # 转换时间列
        if time_col:
            df[time_col] = pd.to_datetime(df[time_col], errors='coerce')
            df = df.dropna(subset=[time_col])
            df = df.sort_values(time_col)
            df = df.reset_index(drop=True)
        
        # 确保数值列是数值类型
        if value_col:
            df[value_col] = pd.to_numeric(df[value_col], errors='coerce')
        
        # 提取元数据
        filename = os.path.basename(filepath)
        meta = extract_metadata_from_filename(filename)
        
        # 从数据中提取设备号
        if not meta['device_id'] and device_col:
            unique_devices = df[device_col].dropna().unique()
            if len(unique_devices) == 1:
                meta['device_id'] = str(unique_devices[0])
        
        return SensorData(
            file_path=filepath,
            df=df,
            device_id=meta['device_id'],
            sensor_type=meta['sensor_type'],
            line=meta['line'],
            shift=meta['shift'],
            time_column=time_col,
            value_column=value_col,
            device_column=device_col,
            original_columns=list(df.columns)
        )
    except Exception as e:
        print(f"加载文件失败 {filepath}: {e}")
        return None


def save_sensor_data(data: SensorData, output_path: str,
                     format: Optional[str] = None) -> bool:
    """保存传感器数据到文件."""
    try:
        if format is None:
            format = detect_file_format(output_path)
        
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        
        if format == 'csv':
            data.df.to_csv(output_path, index=False, encoding='utf-8-sig')
        elif format in ('xlsx', 'xls'):
            data.df.to_excel(output_path, index=False)
        elif format == 'json':
            data.df.to_json(output_path, orient='records', force_ascii=False, indent=2)
        else:
            data.df.to_csv(output_path, index=False, encoding='utf-8-sig')
        return True
    except Exception as e:
        print(f"保存文件失败 {output_path}: {e}")
        return False


def save_dataframe(df: pd.DataFrame, output_path: str) -> bool:
    """保存DataFrame到文件."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        fmt = detect_file_format(output_path)
        if fmt == 'csv':
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
        elif fmt in ('xlsx', 'xls'):
            df.to_excel(output_path, index=False)
        elif fmt == 'json':
            df.to_json(output_path, orient='records', force_ascii=False, indent=2)
        else:
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
        return True
    except Exception as e:
        print(f"保存文件失败 {output_path}: {e}")
        return False


def scan_directory(directory: str, config: Optional[AppConfig] = None,
                   recursive: bool = True) -> List[SensorFile]:
    """扫描目录中的传感器文件."""
    config = config or AppConfig()
    result = []
    
    if not os.path.isdir(directory):
        return result
    
    for root, dirs, files in os.walk(directory):
        for fname in files:
            ext = os.path.splitext(fname)[1].lower()
            if ext not in config.supported_formats:
                continue
            
            fpath = os.path.join(root, fname)
            try:
                stat = os.stat(fpath)
                meta = extract_metadata_from_filename(fname)
                
                sf = SensorFile(
                    path=fpath,
                    filename=fname,
                    device_id=meta['device_id'],
                    sensor_type=meta['sensor_type'],
                    line=meta['line'],
                    shift=meta['shift'],
                    file_size=stat.st_size,
                    format=ext.lstrip('.'),
                    metadata=meta
                )
                result.append(sf)
            except:
                continue
        
        if not recursive:
            break
    
    return result
