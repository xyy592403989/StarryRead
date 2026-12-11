# 星空书城 StarryRead

自建的小说阅读站，跑在飞牛 fnOS 上：前台是手机端阅读站（首页 / 分类 / 搜索 / 详情 / 阅读页），后台自己传书、传封面、管书单。

三套交付形态：

| 形态 | 产物 | 怎么用 |
|---|---|---|
| Docker | `Dockerfile` + `docker-compose.yml` | 飞牛 Docker 项目 / 命令行 `docker compose up -d` |
| 飞牛应用 | `dist/novelsite-2.0.6.fpk` | 应用中心「手动安装」上传，桌面出现「星空书城」 |
| 安卓 | `android/` 工程 → APK | GitHub Actions 自动出包，或 Android Studio 打开直接编译 |

## 一、功能

- 阅读端：首页推荐、分类、热门/最近更新、书籍详情、目录、阅读页（字号调节、夜间模式、阅读进度记忆）、搜索、整本下载/我的下载
- 连接：手机 App 可自动搜索局域网内的星空书城，也可手填局域网 IP 或反向代理域名
- 后台 `/admin`：站长可上传/新建/编辑/删除书籍、章节单章添加、整本粘贴按「第X章」自动切分导入、分类管理、封面上传、站点名称与公告；用户列表可查看注册 IP、公开/停用、重置密码、删除用户（连同其书籍和互动数据）
- 本地书库：后台「书库」分「书城目录（TXT/EPUB/文字版PDF）」和「漫画目录（图片/扫描版PDF）」两个目录，各自扫描；文字版 PDF 提取文字后按小说分章进书城，扫描版 PDF 进漫画；删除书籍只删索引、不动原文件
- 书籍导入已整体放在「书库」：从电脑上传时可直接选「书城 / 漫画」，NAS 扫描用各自的「扫描书城 / 扫描漫画」，不用再切到「书籍」或「工具」
- 听书：系统 TTS 连续入队，不再每句 stop 重启；在线合成预取下一句音频并直接播放，句间/段间不再空 1~2 秒
- 本地语音：优先用 NAS 目录：飞牛应用中心把语音包文件夹授权给本应用，后台填绝对路径即可直接识别，不用再上传；也保留 ZIP 上传（sherpa-onnx VITS：.onnx + tokens.txt + lexicon.txt），多个模型累加，模型常驻内存；多说话人模型可在手机端选音色编号（0～N-1）
- 漫画阅读：PDF 由服务端逐页渲染，手机端全屏单页、左右滑动/点两侧翻页，自动记录页码；书城与漫画分开搜索、分开展示
- 阅读设置：字号、行距、段距、字体在手机本地保存，并在 APK 原生 SharedPreferences 留一份备份，重启后恢复
- 数据：SQLite + 上传图片都在 `/data`（Docker 是命名卷 `novelsite-data`，FPK 同样挂在容器 `/data`）

## 二、Docker 部署（最省事）

```bash
docker compose up -d --build
# 访问 http://NAS_IP:8090
```

后台 `http://NAS_IP:8090/admin`，Docker 默认密码 `tomato123`，改 `docker-compose.yml` 里的 `ADMIN_PASSWORD` 后重建容器。FPK 首次安装默认 `admin`，登录后会被强制要求改密，改完才能进后台功能。

如果 8090 前面有反向代理，应用默认已开启 `TRUST_PROXY=1`，会读取 `X-Forwarded-For`、`X-Real-IP`、`CF-Connecting-IP` 或标准 `Forwarded` 头，Fonu / Lucky / Nginx / NPM / Caddy 都通用。默认只信任本机、内网和 Docker 网段的来源；反代不在这些网段时，用 `TRUSTED_PROXY_IPS=1.2.3.4,10.0.0.0/8` 指定可信反代 IP。直接把 8090 暴露到公网时改回 `TRUST_PROXY=0`，避免伪造请求头绕过登录锁定。

飞牛面板里的做法：Docker → 项目 → 新建，把本目录当项目路径，粘贴 `docker-compose.yml` 即可。

## 三、飞牛 FPK 安装

```bash
python scripts/build_fpk.py     # 生成 dist/novelsite-2.0.6.fpk
```

本机没有官方 `fnpack` 时，脚本按 FPK 目录规范打 tar.gz 并命名 `.fpk`，用于结构自检；正式安装包建议在 Linux 上装 fnpack 后重新打包。

安装：飞牛应用中心 → 手动安装 → 上传 `novelsite-2.0.6.fpk`，桌面出现「星空书城」，入口走 `ui/config` 的 iframe（8090 端口）。FPK 会带上同版本 APK，手机端“检查更新”直接从 NAS 下载，不再跳 GitHub。

FPK 使用飞牛原生 Python 运行，安装 `python312` 依赖，不依赖 Docker。

## 四、安卓 APK

`android/` 是一个 WebView 壳：首次启动进入「连接」页，自己填局域网 IP 或反向代理域名（不再内置固定地址），不要求飞牛账号密码；书架/收藏到「我的」注册登录。

- GitHub Actions：推送后自动编译，产物在 Actions 的 `novelbox-apk` artifact；打 `v*` tag 会自动发 Release
- 本地编译：Android Studio 打开 `android/` 目录，或 `cd android && gradle assembleRelease`
- 签名：GitHub Actions 从仓库 Secrets 读取 `ANDROID_KEYSTORE_BASE64` / `ANDROID_KEYSTORE_PASSWORD` / `ANDROID_KEY_ALIAS` / `ANDROID_KEY_PASSWORD` 签名；证书不进仓库。更换签名证书后，老用户需要卸载旧版重装一次。

## 五、接口速查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/site` | 站点设置 |
| GET | `/api/home` | 首页（分类/热门/最新） |
| GET | `/api/books?category_id=&q=&page=&size=&kind=text\|comic` | 书籍列表（默认书城，kind=comic 取漫画） |
| GET | `/api/books/{id}` | 详情 + 目录 |
| GET | `/api/chapters/{id}` | 正文 + 上下章 |
| GET | `/api/comics/{id}/info` | 漫画页数/信息 |
| GET | `/api/comics/{id}/pages/{n}.jpg` | PDF 第 n 页渲染图 |
| GET | `/api/ads?position=` | 老客户端兼容接口，始终返回空数组 |
| POST | `/api/admin/login` | 取后台 token（`X-Admin-Token`） |
| POST | `/api/admin/upload` | 上传图片 |
| POST | `/api/admin/books/{id}/chapters/bulk` | 整本导入 |

## 六、目录结构

```
StarryRead/
├── app/
│   ├── main.py            # 全部接口与页面路由
│   ├── requirements.txt
│   └── static/            # index.html / app.js / style.css / admin.html / admin.js
├── Dockerfile
├── docker-compose.yml
├── fpk/                   # 飞牛应用工程
├── android/               # 安卓 WebView 工程
├── scripts/
│   └── build_fpk.py
└── .github/workflows/build.yml
```

## 七、安全提示

- 后台密码在数据库里是加密值 + PBKDF2 哈希，不再存明文；但备份包仍用当前后台密码加密，改密后旧备份需要用旧密码解密。
- `USER_SECRET` / `OWNER_SECRET` / `ADMIN_SECRET` / `ADMIN_TOKEN` 未配置时会在数据目录生成随机密钥文件；升级或换数据目录后用户需要重新登录。
- `/api/tts` 单独限制每 IP 每分钟 30 次；全站 API 仍为每分钟 240 次。
- 已内置 `pytest` 安全回归：公开配置不泄露、封面穿越/内网地址、飞牛登录接口删除、默认密码强制修改、改密后旧 token 失效。
- 阅读页插屏广告与后台广告管理模块均已移除；`/api/ads` 与 `/api/ads/interstitial` 仅为老客户端保留空响应。

**不要把 8090 直接映射到公网。** 只让反代（Fonu / Nginx 等）对外，8090 仅在内网可达。

推荐做法：反代域名 → `http://<NAS-IP>:8090`，并在反代层加 Basic Auth；后台 `/admin` 只走内网直连，公网入口直接拒绝。

```nginx
# 对外站点：前台 + Basic Auth，后台一律挡住
server {
    listen 443 ssl;
    server_name book.example.com;   # 换成自己的域名

    auth_basic "restricted";
    auth_basic_user_file /etc/nginx/.htpasswd;

    location /admin {
        return 404;                # 后台仅内网访问，公网不暴露
    }
    location /api/admin {
        return 404;
    }
    location / {
        proxy_pass http://<NAS-IP>:8090;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

`/etc/nginx/.htpasswd` 用 `htpasswd -c /etc/nginx/.htpasswd 用户名` 生成。Fonu 里等价配置为：反代目标填 `http://<NAS-IP>:8090`，开启「基础认证」，并在「自定义路径规则/屏蔽路径」里把 `/admin`、`/api/admin` 设为拒绝。
