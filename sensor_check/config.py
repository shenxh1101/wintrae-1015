"""配置管理模块 - 传感器阈值、单位转换、默认配置."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import json
import os


@dataclass
class SensorThreshold:
    """传感器阈值配置."""
    min_value: float = float('-inf')
    max_value: float = float('inf')
    unit: str = ''
    description: str = ''


@dataclass
class UnitConversion:
    """单位转换配置."""
    from_unit: str
    to_unit: str
    factor: float = 1.0
    offset: float = 0.0


@dataclass
class AppConfig:
    """应用全局配置."""
    supported_formats: List[str] = field(default_factory=lambda: ['.csv', '.xlsx', '.xls', '.json', '.txt'])
    time_column_candidates: List[str] = field(default_factory=lambda: [
        'timestamp', 'time', 'datetime', 'date', 'ts', '采集时间', '时间戳'
    ])
    device_column_candidates: List[str] = field(default_factory=lambda: [
        'device_id', 'device', 'sensor_id', 'sensor', '设备号', '设备ID', '传感器ID'
    ])
    value_column_candidates: List[str] = field(default_factory=lambda: [
        'value', 'val', 'reading', 'measurement', '数值', '采集值', '测量值'
    ])
    thresholds: Dict[str, SensorThreshold] = field(default_factory=dict)
    unit_conversions: Dict[str, UnitConversion] = field(default_factory=dict)
    expected_sampling_interval: float = 1.0  # 秒，用于缺测点检测
    missing_tolerance: float = 1.5  # 允许的时间偏差倍数

    @classmethod
    def load(cls, config_path: Optional[str] = None) -> 'AppConfig':
        """从文件加载配置."""
        config = cls()
        config._load_default_thresholds()
        config._load_default_conversions()
        if config_path and os.path.exists(config_path):
            config._load_from_file(config_path)
        return config

    def _load_default_thresholds(self):
        """加载默认传感器阈值."""
        defaults = {
            'temperature': SensorThreshold(-40, 150, '°C', '温度传感器'),
            'temp': SensorThreshold(-40, 150, '°C', '温度传感器'),
            'pressure': SensorThreshold(0, 1000, 'kPa', '压力传感器'),
            'humidity': SensorThreshold(0, 100, '%RH', '湿度传感器'),
            'vibration': SensorThreshold(0, 50, 'mm/s', '振动传感器'),
            'current': SensorThreshold(0, 500, 'A', '电流传感器'),
            'voltage': SensorThreshold(0, 1000, 'V', '电压传感器'),
            'flow': SensorThreshold(0, 10000, 'L/min', '流量传感器'),
            'rpm': SensorThreshold(0, 20000, 'RPM', '转速传感器'),
            'force': SensorThreshold(0, 100000, 'N', '力传感器'),
            'level': SensorThreshold(0, 100, '%', '液位传感器'),
        }
        self.thresholds.update(defaults)

    def _load_default_conversions(self):
        """加载默认单位转换."""
        conversions = {
            'C_to_F': UnitConversion('°C', '°F', 9/5, 32),
            'F_to_C': UnitConversion('°F', '°C', 5/9, -32*5/9),
            'kPa_to_bar': UnitConversion('kPa', 'bar', 0.01, 0),
            'bar_to_kPa': UnitConversion('bar', 'kPa', 100, 0),
            'kPa_to_MPa': UnitConversion('kPa', 'MPa', 0.001, 0),
            'MPa_to_kPa': UnitConversion('MPa', 'kPa', 1000, 0),
            'mm_to_cm': UnitConversion('mm', 'cm', 0.1, 0),
            'cm_to_mm': UnitConversion('cm', 'mm', 10, 0),
            'L_to_m3': UnitConversion('L', 'm³', 0.001, 0),
            'm3_to_L': UnitConversion('m³', 'L', 1000, 0),
        }
        self.unit_conversions.update({
            f'{c.from_unit}_to_{c.to_unit}': c for c in conversions.values()
        })
        self.unit_conversions.update(conversions)

    def _load_from_file(self, config_path: str):
        """从YAML或JSON文件加载配置."""
        try:
            if config_path.endswith(('.yaml', '.yml')):
                import yaml
                with open(config_path, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f)
            elif config_path.endswith('.json'):
                with open(config_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            else:
                return

            if 'thresholds' in data:
                for key, val in data['thresholds'].items():
                    self.thresholds[key] = SensorThreshold(
                        min_value=val.get('min', float('-inf')),
                        max_value=val.get('max', float('inf')),
                        unit=val.get('unit', ''),
                        description=val.get('description', '')
                    )
            if 'sampling_interval' in data:
                self.expected_sampling_interval = float(data['sampling_interval'])
        except Exception as e:
            print(f"警告: 加载配置文件失败 {config_path}: {e}")

    def get_threshold(self, sensor_type: str) -> SensorThreshold:
        """获取传感器阈值，不区分大小写匹配."""
        sensor_lower = sensor_type.lower().strip()
        if sensor_lower in self.thresholds:
            return self.thresholds[sensor_lower]
        for key, th in self.thresholds.items():
            if key in sensor_lower or sensor_lower in key:
                return th
        return SensorThreshold()

    def convert_unit(self, value: float, from_unit: str, to_unit: str) -> Optional[float]:
        """执行单位转换."""
        if from_unit == to_unit:
            return value
        key = f'{from_unit}_to_{to_unit}'
        if key in self.unit_conversions:
            conv = self.unit_conversions[key]
            return value * conv.factor + conv.offset
        return None
