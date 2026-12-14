# Windows 单机版结构说明

## 当前状态

当前仍是服务器上的 FastAPI + Jinja + SQLite 网站。本次只完成可移植路径整理，未生成、安装或宣称完成 Windows 安装包。

## 合理的第一版路线

完全独立的单机版优先采用 `pywebview + 本地 FastAPI + SQLite`：

- 现有 Python 计价、订单、打印和收支逻辑可以原样复用；
- pywebview 使用 Windows WebView2 显示本地页面，不打开外部浏览器；
- FastAPI 只绑定 `127.0.0.1`，由桌面启动器选择本机端口；
- 不依赖公网服务器，不复制第二套业务逻辑；
- 最终用 PyInstaller 打包，再用 Inno Setup 或 WiX 制作安装、卸载和快捷方式。

Tauri 适合远程网站壳或已经有 Rust/前端应用的项目。完全单机时仍需携带 Python sidecar，生命周期、端口和安装资源处理更复杂，因此不作为当前首选。

## 资源与用户数据分离

只读程序资源：

```text
app/templates
app/static
Python 模块
```

可写用户数据：

```text
%LOCALAPPDATA%\LvLvShun\data\lvlvshun.sqlite3
%LOCALAPPDATA%\LvLvShun\data\drawing_orders\images
%LOCALAPPDATA%\LvLvShun\backups
```

服务器运行时保持原路径：

```text
/home/ubuntu/lvlvshun/data
```

`app/paths.py` 统一解析上述路径，并继续支持：

```text
LVLVSHUN_RESOURCE_DIR
LVLVSHUN_DATA_DIR
LVLVSHUN_DB_PATH
```

## 后续打包目录

真正开始桌面阶段时再新增独立目录，避免现在放入不能运行的空壳：

```text
desktop/
  launcher.py
  window.py
  first_run.py
  packaging/
    lvlvshun.spec
    installer.iss
```

桌面层只负责启动、窗口、单实例、关闭和错误提示；订单、计价、收款、导出与打印继续调用现有服务端模块。

## 第一版必须实际验证

- 首次启动创建本地数据目录和管理员账号，不内置密码；
- 重启后账号、订单、图纸和收款仍存在；
- Excel 下载能保存到用户选择的位置；
- 打印与打印预览在 WebView2 中可用；
- 断网时仍可用，端口不暴露到局域网；
- 卸载默认不删除用户数据库，并明确提供备份位置；
- 安装、卸载、桌面快捷方式和开始菜单均在真实 Windows 环境验证。

完成这些验证之前，只能称为“桌面原型”或“打包候选”，不能称为已完成单机软件。
