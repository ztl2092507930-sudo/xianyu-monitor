from dataclasses import dataclass


@dataclass
class Settings:
    db_path: str = "xianyu.db"
    scan_interval: float = 15.0       # 每任务每轮轮询间隔（秒）
    task_spacing: float = 2.0         # 同轮内任务间错峰间隔（秒）
    ws_port: int = 8000
    fail_threshold: int = 5          # 连续失败达此阈值停源（P2 用）
