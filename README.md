# 铝铝顺 · 门店业务系统

面向铝材门店的浏览器应用，支持客户管理、接单算料、绘图计价、生产单打印和收支管理。使用 FastAPI、Jinja2 和 SQLite。[线上登录入口](https://lls.shuoyue.cloud/)

## 在 Windows 上运行

在仓库根目录打开 PowerShell。以下命令为本机创建独立环境，并在首次启动时初始化管理员。默认用户名为“总管理员”。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:LVLVSHUN_SESSION_SECRET = python -c "import secrets; print(secrets.token_urlsafe(48))"
$env:LVLVSHUN_BOOTSTRAP_ADMIN_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host '设置首个管理员密码' -AsSecureString)).Password
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8200
```

打开 [本机登录页](http://127.0.0.1:8200/login)。首次初始化后，停止服务并执行 `Remove-Item Env:LVLVSHUN_BOOTSTRAP_ADMIN_PASSWORD`。以后启动只需要配置会话密钥并运行最后一条命令。更换会话密钥会使原有会话失效。

默认数据库为 `data/lvlvshun.sqlite3`，绘图图片放在 `data/drawing_orders/images/`。可用 `LVLVSHUN_DATA_DIR` 指定独立的数据目录。首次运行会生成新库，生产业务数据需另行备份。

## 代码与验证

- `app/main.py` 定义路由，`app/templates/` 和 `app/static/` 提供浏览器界面。
- `app/drawing_domain.py`、`app/drawing_pricing.py` 负责绘图与计价。[雕刻与弯圆规则](docs/DW_RULES.md)
- `app/database.py` 和 `app/migrations.py` 管理数据库初始化与迁移。[运行手册](docs/RUNBOOK.md)

在仓库根目录运行 `python -m unittest discover -s tests -v`。启动后访问 [健康检查](http://127.0.0.1:8200/health)。

## 许可证

本项目的原创代码使用 [MIT 许可证](LICENSE)。随附的 html2canvas 由其作者按 MIT 许可发布，版权声明见 [库文件](app/static/html2canvas.min.js)。
