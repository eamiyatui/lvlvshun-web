# 铝铝顺运行手册

## 服务

- 项目目录：`/home/ubuntu/lvlvshun`
- systemd：`lvlvshun.service`
- 站点：`https://lls.shuoyue.cloud`
- 环境变量文件：`/etc/lvlvshun.env`，权限必须为 `600`。

环境变量文件至少包含：

```text
LVLVSHUN_SESSION_SECRET=<不少于32字符的随机值>
```

仅在全新数据库没有管理员时，临时加入：

```text
LVLVSHUN_BOOTSTRAP_ADMIN_PASSWORD=<首次管理员密码>
```

管理员创建成功后立即删除该临时变量。源码中不得保存密码或会话密钥。

## 部署检查

```bash
cd /home/ubuntu/lvlvshun
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m py_compile app/*.py
sudo systemctl restart lvlvshun
sudo systemctl status lvlvshun --no-pager -l
sudo journalctl -u lvlvshun -n 80 --no-pager
```

然后检查：

- `/health` 返回 `ok`。
- 未登录访问业务页会跳转 `/login`。
- 管理员可登录，测试账户不可登录。
- 雕刻与弯圆页可加载材料、客户和历史订单。
- 保存一张测试图时，前后端金额一致且 `price_audit_status=verified`。

## 数据库迁移

- 启动时自动执行 `schema_migrations` 中尚未执行的版本。
- 迁移必须可重复运行，禁止在启动代码中清空用户或重建历史订单。
- 旧订单保留 `price_audit_status=legacy`；新订单由服务器核价。

## 回滚

1. 停止服务。
2. 从最近的 `backups/codex_*` 恢复代码和 SQLite 数据库。
3. 恢复对应 systemd 文件与环境变量文件。
4. 启动服务并检查日志、登录和订单页面。

