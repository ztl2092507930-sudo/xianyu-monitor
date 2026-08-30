from dataclasses import dataclass


@dataclass
class Settings:
    db_path: str = "xianyu.db"
    scan_interval: float = 300.0      # 每任务每轮轮询间隔（秒）—— 300s 起步，压低请求量防风控
    task_spacing: float = 8.0         # 同轮内任务间错峰基数（秒），实际再加 3-10s 随机
    ws_port: int = 8000
    fail_threshold: int = 5          # 连续失败达此阈值停源
    empty_streak_threshold: int = 3  # 连续空结果达此轮数触发健康复核
    user_inactive_days: float = 10.0 # 用户超过 N 天未登录则暂停其任务扫描（须大于会话 7 天 TTL）
    max_tasks_per_user: int = 5      # 每用户最多任务数（0=不限）—— 控制总请求量
