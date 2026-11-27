import math
import re
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Slope:
    height: float
    angle: float
    platform_width: float
    length_unit: str
    angle_unit: str

    def __post_init__(self):
        for key in ("height", "angle", "platform_width"):
            value = getattr(self, key)
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"{key} 必须为有限数值")
        if self.length_unit != "m" or self.angle_unit != "deg":
            raise ValueError("首版使用长度单位 m、角度单位 deg")
        if self.height <= 0 or self.platform_width <= 0:
            raise ValueError("坡高与平台宽度必须大于 0")
        if not 0 < self.angle < 90:
            raise ValueError("坡角必须大于 0° 且小于 90°")
        self.segments()

    def segments(self):
        tangent = math.tan(math.radians(self.angle))
        crest_x = self.height / tangent if tangent else math.inf
        if not math.isfinite(crest_x) or crest_x <= 0:
            raise ValueError("坡顶超出可表达的坐标范围")
        return ((-self.platform_width, 0.0, 0.0, 0.0), (0.0, 0.0, crest_x, self.height))


def check_label(label: str) -> str:
    if not isinstance(label, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", label):
        raise ValueError("output_name 仅支持字母、数字、连字符和下划线，长度 1～48")
    if re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", label):
        raise ValueError("output_name 为 Windows 保留名称")
    return label


def check_readback(slope: Slope, raw_rows):
    """Validate Pre's displayed cells against the intended geometry."""
    if len(raw_rows) != 2 or any(len(row) != 4 for row in raw_rows):
        raise ValueError("Pre 线段表应有两行，每行四个端点坐标")
    rows = [[float(value) for value in row] for row in raw_rows]
    if not all(math.isfinite(value) for row in rows for value in row):
        raise ValueError("Pre 回读到了非有限坐标")
    platform, face = rows
    if platform[2:] != face[:2] or platform[1] != platform[3] or face[2] <= face[0]:
        raise ValueError("Pre 回读的坡脚邻接、平台水平性或上坡方向不符")
    errors = []
    for raw, actual, expected in zip(raw_rows, rows, slope.segments()):
        row_errors = []
        for cell, read, wanted in zip(raw, actual, expected):
            delta = read - wanted
            if delta:
                # Pre renders decimal text and may omit trailing zeroes.
                rounding = min(0.0005, 0.5 * 10 ** Decimal(cell).as_tuple().exponent)
                if wanted == 0 or abs(delta) > rounding + 1e-12:
                    raise ValueError(f"Pre 回读坐标 {cell} 与目标 {wanted:.12g} m 不符")
            row_errors.append(delta)
        errors.append(row_errors)
    height = face[3] - face[1]
    width = platform[2] - platform[0]
    angle = math.degrees(math.atan2(height, face[2] - face[0]))
    if abs(angle - slope.angle) > 0.005:
        raise ValueError(f"Pre 回读坡角 {angle:.9g}° 超过允许偏差 0.005°")
    return {
        "source": "NPR-DDA S.2D-Pre V1.1 reopen / tableViewPolyline",
        "columns": ["X1(m)", "Y1(m)", "X2(m)", "Y2(m)"],
        "displayed_rows": raw_rows,
        "segments": len(rows),
        "adjacency": [[0, 1], [1, 2]],
        "vertices_m": [platform[:2], platform[2:], face[2:]],
        "measured": {"height_m": height, "platform_width_m": width, "angle_deg": angle},
        "error": {
            "height_m": height - slope.height,
            "platform_width_m": width - slope.platform_width,
            "angle_deg": angle - slope.angle,
            "endpoints_m": errors,
        },
        "limits": {"max_endpoint_error_m": 0.0005, "max_angle_error_deg": 0.005},
    }
