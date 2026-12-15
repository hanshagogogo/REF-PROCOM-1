# REF Procom 看板 · 内网部署说明

一个零依赖的 Python 服务，负责托管页面并把数据集中存进 SQLite。部署完成后，所有同事访问同一个内网地址，改的是同一份数据，操作日志也集中在你这里。

## 目录结构

```
ref-procom/
├── server.py            后端主程序（Python 3.8+，无需安装任何第三方库）
├── public/
│   └── index.html       看板页面（前端，唯一需要发给别人的东西由服务自动托管）
├── data/
│   ├── seed.json        初始数据（69 个卖点 / 280 个型号）
│   └── procom.db        运行后自动生成的 SQLite 数据库
├── import_state.py      把旧的 JSON 备份导入数据库（可选）
├── procom.service       systemd 服务文件（Linux）
└── README.md
```

## 一、五分钟跑起来（先在本机试）

1. 确认有 Python 3.8 以上：`python3 -V`
2. 进入目录：`cd ref-procom`
3. 改口令（重要）：编辑 `server.py` 顶部默认值，或启动时用环境变量传入
   ```bash
   export PROCOM_EDIT_KEY='你的编辑口令'
   export PROCOM_ADMIN_KEY='你的日志口令'
   ```
4. 启动：
   ```bash
   python3 server.py
   ```
   看到 `REF Procom 看板服务已启动： http://0.0.0.0:8080` 即成功。
5. 浏览器打开 `http://localhost:8080`。此时顶部不会出现橙色条，说明已连上服务。

第一次启动会用 `data/seed.json` 初始化数据库，之后所有修改都写进 `data/procom.db`。

## 二、环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `PROCOM_PORT` | 8080 | 监听端口 |
| `PROCOM_DB` | `./data/procom.db` | 数据库路径 |
| `PROCOM_EDIT_KEY` | 2026 | 编辑口令。团队输入它即可改文案、调顺序，但看不到日志 |
| `PROCOM_ADMIN_KEY` | 2026 | 管理员口令。输入它既能编辑，也能看完整操作日志 |
| `PROCOM_BASIC` | 空 | 设为 `user:pass` 后，全站需要 HTTP Basic 认证，连打开页面都要账号 |

建议把两个口令改成不同的值：团队用编辑口令，你自己用管理员口令。脚本里默认的 2026 只是方便试跑。

## 三、正式部署（Linux 服务器）

假设放在 `/opt/ref-procom`，运行账号 `procom`：

```bash
sudo mkdir -p /opt/ref-procom
sudo cp -r ref-procom/* /opt/ref-procom/
sudo useradd -r -s /bin/false procom
sudo chown -R procom:procom /opt/ref-procom

sudo cp /opt/ref-procom/procom.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ref-procom
sudo systemctl status ref-procom
```

`procom.service` 里已经把口令写成 `Environment=`，先改掉再用。日志查看：`journalctl -u ref-procom -f`。

### 反向代理（可选，但推荐）

用 Nginx 套一层，方便加 HTTPS 和域名：

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    client_max_body_size 32m;
}
```

页面里所有接口都用相对路径（`api/state`），所以挂在子路径下也能正常工作。

### 防火墙

只需放行你选的端口（或只放行 Nginx 的 443），数据库文件不需要对外。

## 四、数据与备份

- 数据全部在 `data/procom.db`（SQLite，WAL 模式）。热备一条命令：
  ```bash
  sqlite3 data/procom.db ".backup '/backup/procom-$(date +%F).db'"
  ```
  没有 sqlite3 命令行时，直接停服务后 `cp` 也是安全的。
- 操作日志存在 `logs` 表，服务只追加、不覆盖。
- 恢复初始数据：停服务 → 删除 `data/procom.db*` → 重启，会重新从 `seed.json` 建库。

## 五、把你现在浏览器里的修改搬过去

之前你在单文件版本里改的译文和日志存在浏览器里，部署后服务端以 `seed.json` 为准，需要迁移一次：

1. 打开旧的单文件版本，点「导出」→「数据备份 .json」，得到 `ref-procom-backup-xxxx.json`
2. 在服务器上执行：
   ```bash
   python3 import_state.py ref-procom-backup-xxxx.json data/procom.db
   ```
3. 刷新页面即可看到迁移后的数据；脚本会把备份里的日志一并写入 `logs` 表。

## 六、日常使用说明

- 同事只需打开同一个网址，无需安装、无需下载文件。
- 改文案：点「编辑模式」，输入姓名 + 编辑口令。
- 你看日志：点「编辑模式」，输入姓名 + **管理员口令**，「操作日志」标签才会出现。
- 保存是自动的，顶部会出现「已同步 / Synced」；如果是「保存中」，说明正在写库。
- 若两个人同时改到同一份数据，后保存的人会看到橙色提示，可选择「载入最新」或「用我的覆盖」，不会静默丢数据。

## 七、常见问题

**页面顶部出现橙色「离线模式」**
说明你是用 `file://` 直接双击打开的本地文件，而不是通过 `http://` 访问服务。必须通过网址访问才能同步。

**保存时提示口令无效**
编辑口令配错了，或服务端改了口令但页面还开着旧的。刷新页面重新输入。

**两个人同时保存出现冲突提示**
这是预期行为。点「载入最新」会丢掉你本地未提交的那一次修改，点「用我的覆盖」会覆盖对方的修改。建议约定同一时间只有一个人编辑同一卖点。

**要不要上 HTTPS**
内网也建议上 HTTPS，尤其是跨网段访问。用 Nginx 配证书即可，服务本身不用改。

**能不能多人同时在线编辑**
这个方案是「乐观并发」：不会互相覆盖，但也不是实时协同。同一时刻两人改同一条文案时，后提交的人会被拦下确认。团队规模在十人以内足够用。