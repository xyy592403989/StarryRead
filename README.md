# 星空书城 StarryRead

自建的小说阅读站，跑在飞牛 fnOS 上：前台是手机端阅读站（首页 / 分类 / 搜索 / 详情 / 阅读页），后台自己传书、传封面、配广告。

三套交付形态：

| 形态 | 产物 | 怎么用 |
|---|---|---|
| Docker | `Dockerfile` + `docker-compose.yml` | 飞牛 Docker 项目 / 命令行 `docker compose up -d` |
| 飞牛应用 | `dist/novelsite-1.0.0.fpk` | 应用中心「手动安装」上传，桌面出现「星空书城」 |
| 安卓 | `android/` 工程 → APK | GitHub Actions 自动出包，或 Android Studio 打开直接编译 |

## 一、功能

- 阅读端：首页轮播广告、分类、热门/最近更新、书籍详情、目录、阅读页（字号调节、夜间模式、阅读进度记忆）、搜索
- 后台 `/admin`：书籍 CRUD、章节单章添加、整本粘贴按「第X章」自动切分导入、分类管理、封面/广告图片上传、广告位管理、站点名称与公告
- 广告位：`home_banner` 首页轮播、`feed` 首页信息流、`reader_bottom` 阅读页底部
- 数据：SQLite + 上传图片都在 `/data`（Docker 是命名卷 `novelsite-data`，FPK 同样挂在容器 `/data`）

## 二、Docker 部署（最省事）

```bash
docker compose up -d --build
# 访问 http://NAS_IP:8090
```

后台 `http://NAS_IP:8090/admin`，默认密码 `tomato123`，改 `docker-compose.yml` 里的 `ADMIN_PASSWORD` 后重建容器。

飞牛面板里的做法：Docker → 项目 → 新建，把本目录当项目路径，粘贴 `docker-compose.yml` 即可。

## 三、飞牛 FPK 安装

```bash
python scripts/build_fpk.py     # 生成 dist/novelsite-1.0.0.fpk
```

本机没有官方 `fnpack` 时，脚本按 FPK 目录规范打 tar.gz 并命名 `.fpk`，用于结构自检；**正式安装包建议在 Linux 上装 fnpack 后重新打包**（`fnpack build --nosign`），因为 fnOS 新版对安装包有签名校验。

安装：飞牛应用中心 → 手动安装 → 上传 `novelsite-1.0.0.fpk`。安装后桌面出现「星空书城」，入口走 `app/ui/config` 的 iframe（8090 端口），后台入口仅管理员可见。

FPK 目录即工程本身：

```
fpk/
├── manifest              # appname / version / service_port=8090 / 桌面入口
├── ICON.PNG, ICON_256.PNG
├── config/privilege      # run-as=package
├── config/resource       # docker-project（app/docker）+ 无共享目录
├── cmd/                  # install/upgrade/uninstall 生命周期脚本
└── app/
    ├── docker/docker-compose.yaml   # 由 fnOS Docker 项目拉起容器
    ├── novelsite/                   # 构建时从 app/ 同步进来的源码
    └── ui/config + images/icon_*.png
```

> 注意：FPK 依赖飞牛上已安装 Docker 应用；`build: ../novelsite` 让 compose 现场构建镜像，不需要预推镜像仓库。

## 四、安卓 APK

`android/` 是一个 WebView 壳：首次启动进入「连接飞牛」页，自己填局域网 IP 或反代域名（不再内置固定地址）；可以同时填飞牛账号，进站后自动用 fnOS 账号登录。

- GitHub Actions：推送后自动编译，产物在 Actions 的 `novelbox-apk` artifact；打 `v*` tag 会自动发 Release
- 本地编译：Android Studio 打开 `android/` 目录，或 `cd android && gradle assembleRelease`
- 签名：默认用 debug 签名，方便直接装；要上架再换自己的 keystore

## 五、接口速查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/site` | 站点设置 |
| GET | `/api/home` | 首页（轮播/分类/热门/最新/信息流广告） |
| GET | `/api/books?category_id=&q=&page=&size=` | 书籍列表 |
| GET | `/api/books/{id}` | 详情 + 目录 |
| GET | `/api/chapters/{id}` | 正文 + 上下章 |
| GET | `/api/ads?position=` | 指定广告位 |
| POST | `/api/admin/login` | 取后台 token（`X-Admin-Token`） |
| POST | `/api/admin/upload` | 上传图片 |
| POST | `/api/admin/books/{id}/chapters/bulk` | 整本导入 |

## 六、目录结构

```
novel-site/
├── app/
│   ├── main.py            # 全部接口与页面路由
│   ├── requirements.txt
│   └── static/            # index.html / app.js / style.css / admin.html / admin.js
├── Dockerfile
├── docker-compose.yml
├── fpk/                   # 飞牛应用工程
├── android/               # 安卓 WebView 工程
├── scripts/
│   ├── build_fpk.py
│   ├── make_icons.py
│   └── push_github.py     # 用 REST API 把仓库推上 GitHub（无需本机 git）
├── docs/icon.png
└── .github/workflows/build.yml
```

## 七、安全提示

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

## 1.6.12 新增（手机端）

- 外观：跟随系统 / 浅色 / 深色 / 水墨屏 四档，可在「我的 → 外观」切换
- 用户管理：手机端直接修改后台登录密码（原密码校验，新密码 ≥4 位）
- 语音配置：本地离线引擎（可选本地模型库中的 piper 模型）或 Edge 在线语音（9 个中文音色）
- 关于应用：简介与作者信息
- 设置 → 服务器地址：Android 端可直接改地址并重连（支持外网 https 反代）
- 登录：支持飞牛 fnOS 账号直接登录（账号密码只用于向你的 NAS 校验，不保存）；也保留本站读者/作者账号
