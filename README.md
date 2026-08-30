# 闲鱼上新监控 (Xianyu Monitor)

多用户闲鱼商品监控与匹配系统：关键词订阅、自动扫描、实时匹配推送、多账号风险隔离、内网穿透外网访问与微信通知。

## 功能特性

### 监控与匹配
- **多用户任务管理**：每个用户可创建多个监控任务（关键词、价格区间、排除词、上架时间），任务启用/停用随时切换
- **mtop-http 扫描引擎**：接口直调扫描，无需启动浏览器，资源占用低
- **三档扫描频率**：经济 / 标准 / 极速，按需选择
- **实时匹配流**：WebSocket 推送匹配结果，支持历史查看与清理

### 多账号风险隔离
- **系统账号池**：多账号轮询分配，自动负载分担；单个账号异常不影响整体
- **用户专属账号**：用户可扫码绑定自己的闲鱼号，任务切换为专属号扫描，与系统账号池完全隔离
- **健康监控**：实时记录每个账号的扫描状态与失败次数，异常自动降级
- **风控退避**：接口异常自动退避重试，token 过期自动 warmup

### 外网访问与通知
- **cpolar 内网穿透监控**：三层兜底检测公网地址（管理 API → CLI → 服务日志），60 秒轮询
- **Server酱 微信推送**：公网域名变化自动推送到微信，点击直达管理台；支持测试推送与手动检测
- **Android 客户端**：Compose 实现的移动端，支持任务管理、匹配流、WebSocket 实时通知

## 技术栈

| 层 | 技术 |
|----|------|
| 后端 | Python 3.10+ / FastAPI / Uvicorn / SQLite |
| 扫描 | mtop-http 接口直调 |
| 前端 | 单页应用（内嵌于 FastAPI） |
| 移动端 | Kotlin / Jetpack Compose / Retrofit / OkHttp / WebSocket |
| 穿透 | cpolar |
| 通知 | Server酱 (sctapi.ftqq.com) |

## 快速开始

### 环境要求
- Python 3.10+
- （可选）Android Studio 构建移动端

### 启动后端

```bat
:: Windows 一键启动（自动装依赖、清理端口占用）
START-backend.bat
```

或手动：

```bash
pip install -e backend
python -m xianyu_monitor.app
```

启动后访问 http://127.0.0.1:8000/app 进入管理台。

### 添加扫描账号

```bash
# 扫码添加系统账号池账号
python -m xianyu_monitor.addaccount 账号名
```

或在管理台「我的闲鱼号」卡片扫码绑定个人专属号。

### 构建 Android 客户端（可选）

```bat
cd android
build-apk.bat
```

## 项目结构

```
├── backend/
│   ├── xianyu_monitor/        # 后端主包
│   │   ├── api.py             # FastAPI 路由 + 内嵌前端
│   │   ├── app.py             # 应用入口
│   │   ├── scanner.py         # 扫描调度引擎
│   │   ├── matcher.py         # 关键词/价格匹配
│   │   ├── store.py           # SQLite 数据层
│   │   ├── cpolar.py          # cpolar 公网地址检测
│   │   ├── notifiers.py       # Server酱 微信推送
│   │   ├── webbind.py         # 扫码绑定闲鱼号
│   │   └── sources/           # 扫描源（mtop_http / fake）
│   └── tests/                 # pytest 测试
├── android/                   # Android Compose 客户端
└── docs/                      # 开发文档
```

## 免责声明

本项目仅供学习交流，请勿用于任何违反平台规则的用途。使用本项目产生的任何后果由使用者自行承担。

## License

[MIT](LICENSE)
