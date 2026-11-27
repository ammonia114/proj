# 校园失物招领 · 杭州电子科技大学绍兴校区

Flask、SQLite、本地图片存储、Caddy 和 Docker Compose。四个主入口为物品信息输入、招领、寻物和公共聊天。账号、私信、收藏、历史发布及认领从左上角进入。管理后台位于 /admin。

## 本地启动

需要 Python 3.12。Three.js r180 已随项目打包，基础页面及 3D 查看器无需在运行时下载 npm 依赖。开发服务仅绑定本机。

Windows PowerShell，在解压后的项目目录运行：

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app wsgi migrate
.\.venv\Scripts\python.exe -m flask --app wsgi run --host 127.0.0.1 --port 8000
~~~

在没有有效会话的浏览器中打开 [本地网站](http://127.0.0.1:8000/) 时，先选择「登录」或「不登录使用」。登录支持邮箱验证码和恢复码。选择「不登录使用」会建立访客设备会话。已有有效会话时直接进入站点。 [无会话时直接打开登录面板](http://127.0.0.1:8000/?login=1)

从「账号设置」退出时，系统回收符合条件的新访客编号，并使旧恢复码失效。账号曾发帖、修改资料、使用恢复码或产生收藏、认领、消息等记录时会保留原编号。升级前的账号沿用原有编号。

本机测试 SMTP 和后台时，通过操作系统环境变量设置对应配置。管理员登录需要配置 `ADMIN_USER` 和 `ADMIN_PASSWORD_HASH`，密码哈希可用下文的 Werkzeug 命令生成。请在开发模式使用测试账号和数据。

左上角的「账号与信用」可修改昵称和公开联系方式。昵称用于启事、公共聊天和私信，四位编号继续用于识别账号和提及。公开联系方式取当前账号资料，修改或清空后已发布的有效启事详情会同步更新。留空时发布启事会给出提示，用户可继续发布或先设置联系方式。

可从他人启事卡片或详情页举报寻物与招领帖子。选择原因并提交后，管理员在「内容举报」中查看、处理或下架帖子。同一账号对同一帖子只能提交一次举报。

Linux 使用 python3.12 -m venv .venv，并将上面的 Python 路径替换为 .venv/bin/python。

~~~text
python -m unittest discover -s tests -v
~~~

自动化测试在独立的临时数据库运行。验证码流程使用替代投递函数。真实邮件、线上地图和部署验收需要对应环境。

## Ubuntu 24.04 部署

将整个项目上传到授权服务器的固定目录，例如 /opt/campus-lost-found。将正式域名的 DNS 指向该机器，开放 TCP 80、443。UDP 443 用于 HTTP/3。需要 sudo 权限。

~~~bash
sudo bash scripts/install-docker.sh
sudo bash scripts/manage.sh init
~~~

第一次执行 init 会建立数据目录和 .env 后退出，供配置正式参数。生成应用密钥可用 python3 -c 'import secrets; print(secrets.token_hex(32))'。在装有项目依赖的环境里，交互生成 Werkzeug 密码哈希：

~~~text
python -c "from getpass import getpass; from werkzeug.security import generate_password_hash; print(generate_password_hash(getpass()))"
~~~

在 .env 设置 DOMAIN、SECRET_KEY、ADMIN_USER、ADMIN_PASSWORD_HASH。密码哈希整体保持单引号。SMTP 配置包括 SMTP_HOST、SMTP_PORT、SMTP_MODE、SMTP_USER、SMTP_PASSWORD 和 SMTP_FROM。SMTP_MODE 使用 starttls 或 tls。使用 163 邮箱发验证码时，SMTP_HOST 为 smtp.163.com，端口为 465，模式为 tls，SMTP_PASSWORD 填客户端授权码。在线地图设置 AMAP_KEY、AMAP_SECURITY_CODE 和 AMAP_CENTER，启事和交接可在底图上直接点击选点。没有 SMTP 或高德配置时，访客、恢复码、平面图和手工地点可继续使用。请使用受控渠道填写 .env，并保留 SECRET_KEY 以恢复已有会话。

全功能验收及 SMTP 联调通过后，部署时将 REQUIRE_CHAT_PROFILE 设为 1。启动该配置后，服务端仅允许已绑定验证邮箱并设置昵称的用户查看或发送公共聊天和私信。默认值 0 供开发联调使用。

在入口的邮箱地址栏输入 `admin`，即可切换到管理员密码登录。也可直接打开 `/admin`。云端 IP 预览可通过 `sudo python3 scripts/configure-ip-preview.py admin` 交互配置管理员，公网运行使用部署环境中的专用密码哈希。

「服务控制」可将公开站点切换到维护状态，操作会记录到审核日志。维护期间管理员仍可进入后台和恢复服务。「帖子管理」可按启事类型、状态、编号或关键词查找并下架、恢复；「内容审核」包含消息待审和举报处理。管理员和访客均可从各自的「账号设置」退出本次会话。

~~~bash
sudoedit .env
sudo bash scripts/manage.sh init
sudo bash scripts/manage.sh health
~~~

Caddy 自动签发和续期 HTTPS 证书。Flask 由 Gunicorn 运行，业务端口只在容器网络内可见。SQLite WAL、图片、地图、滚动备份与 TLS 状态分别持久化。应用只通过数据库中有效的启事和地图版本提供对应文件。

### 维护命令

| 命令 | 用途 |
| --- | --- |
| sudo bash scripts/manage.sh health | 检查迁移状态及公网域名对应的本机 HTTPS 链路 |
| sudo bash scripts/manage.sh cleanup | 清理到期文件、过宽限期启事、失效验证码和过时限流记录 |
| sudo bash scripts/manage.sh backup | SQLite 在线快照、图片与地图的增量对象以及运行配置 |
| sudo bash scripts/manage.sh update | 构建新镜像，停写后备份，迁移并检查健康，失败时回滚 |
| sudo bash scripts/manage.sh restore SNAPSHOT --yes | 验证快照，备份现状，停机恢复数据与配置，清理过期数据后启动 |
| sudo bash scripts/manage.sh rollback -- --yes | 回到上一版本的应用镜像及对应快照 |

init 会安装按小时清理和每日备份的 systemd 定时器，可用 systemctl list-timers campus-cleanup.timer campus-backup.timer 查看。Docker JSON 日志自动轮转。默认保留最近 7 天且最多 2 GiB 的本地备份。快照和 blobs 目录需成对保管，config.env 含运行凭据，应限制访问。手动回滚依赖上一镜像和未被轮转淘汰的快照。对安装目录执行代码更新时保留 .env、data、backups 和 .rollback-snapshot。

## 地图资源

- 内置校园总图取自[校方报到指南](https://ic.hdu.edu.cn/2026/0916/c14110a300409/page.htm)。平面图点位是相对于该图的选点，西、东、南、北门暂作为可选公共交接点，上线前可在后台调整。
- 管理后台的「地图与地点」可创建地点和别名，设置楼栋、楼层、是否为公共交接点，并分别录入高德经纬度、每份平面图的相对位置、每份 GLB 的坐标和节点。
- 平面图上传 JPEG、PNG、WebP 或 GIF，展示使用服务端转换的地图资源。默认地图不含真实楼层图，可按楼栋和楼层上传其他版本。
- 使用同一地点 ID 关联表单、详情、筛选与认领交接。平面图坐标从左上角开始，X、Y 的取值范围是 0–1。高德使用固定校区中心，安全密钥由后端代理添加，不请求浏览器定位权限。代理配置参照[高德安全密钥文档](https://lbs.amap.com/api/javascript-api-v2/guide/abc/jscode)。

### 校园 3D 模型

打开「校园地图」并选择「3D 校园」，网站这时才加载内置的 hdu-shaoxing-campus-v1.glb。西门初始视角会以较近的距离取景。电脑用左键拖动旋转、中键拖动平移和滚轮缩放，手机可用双指缩放和平移。也可直接北向俯视、复位，或点击建筑网格和标签来高亮选点。窄屏会自动调整取景、隐藏重叠的标签，地点列表仍可选择全部已启用地点。平面图界面隐藏内置底图左上角的标题图样，地点坐标按原图校准。

迁移 004_campus_model.sql 登记了原始 GLB 的 25 个地点节点，沿用业务系统中的地点 ID。致诚路、信雅路及四个球场同时加入平面图。绍信学生公寓 4 号楼保留为独立列表地点，模型中的网格对应公寓组团。地图属于校园导览示意，图上的点位为模型局部坐标。高德坐标和公共交接资格由后台单独维护。

初次迁移会启用内置模型。升级前已有启用模型时，后台会保留原选择，并将内置模型登记为可切换版本。备份和恢复会随快照处理模型文件与地点关联。

上传替代版本时，请使用 22 MiB 以内的自包含 GLB 2.0，贴图可内嵌 PNG/JPEG。后台可录入节点名、标签的 X/Y/Z 坐标和相机配置。相机的 position 和 target 为场景坐标，north 为世界 XZ 平面的正北向量。已有数据升级时按「维护命令」操作。模型加载失败时可切换平面图或地点列表。

## 上线验收

- 用两个浏览器和一组真实 SMTP 凭据验证验证码投递、跨设备邮箱登录、会话恢复和旧恢复码失效。
- 在目标 2 GB 内存、40 GB 磁盘实例上跑并发发布及轮询，检查 Gunicorn 内存、磁盘余量、SQLite 锁等待和图片转码时间。
- 配置真实高德中心和点位，在部署域名验证地图请求、固定中心及选点。上线前核定公共交接点和审核词表。
- 用测试数据演练正式 HTTPS 下的容器重启、升级失败回滚、备份恢复、到期隐藏及宽限期清理。

代码结构包括 campus/ 下的 Flask 业务模块与前端、migrations/ 下的 SQL 迁移、scripts/ 下的 Ubuntu 脚本，以及 tests/ 下的本地验收用例。Third-party notices 见 THIRD_PARTY.md。
