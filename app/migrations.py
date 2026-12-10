"""数据库版本迁移：每次启动只跑还没执行过的步骤，解决「新库/老库字段不一致」。"""
SCHEMA_VERSION = 8


def _cols(c, table):
    return [r[1] for r in c.execute("PRAGMA table_info(%s)" % table).fetchall()]


def _add(c, table, name, ddl):
    cols = _cols(c, table)
    if not cols:
        # 表已被移除（如广告模块下线），不再补列
        return
    if name not in cols:
        c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, ddl))


def _v1(c):
    """1.11 之前的归属/标签/段落评论字段。"""
    _add(c, "books", "owner_id", "INTEGER DEFAULT 0")
    _add(c, "books", "tags", "TEXT DEFAULT ''")
    _add(c, "comments", "parent_id", "INTEGER DEFAULT 0")
    _add(c, "comments", "para", "INTEGER DEFAULT 0")
    _add(c, "comments", "pinned", "INTEGER DEFAULT 0")
    _add(c, "books", "public", "INTEGER DEFAULT 1")


def _v2(c):
    """1.11–1.13：草稿/定时发布、搜索命中数、段落进度。"""
    _add(c, "chapters", "status", "INTEGER DEFAULT 1")
    _add(c, "chapters", "publish_at", "TEXT DEFAULT ''")
    _add(c, "books", "publish_at", "TEXT DEFAULT ''")
    _add(c, "search_log", "hits", "INTEGER DEFAULT -1")
    _add(c, "user_state", "last_para", "INTEGER DEFAULT 0")


def _v3(c):
    """1.14：行为事件表（转化漏斗/搜索热度）。"""
    c.executescript("""
    CREATE TABLE IF NOT EXISTS events(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT DEFAULT '',
        book_id INTEGER DEFAULT 0,
        chapter_id INTEGER DEFAULT 0,
        device TEXT DEFAULT '',
        user_id INTEGER DEFAULT 0,
        day TEXT DEFAULT '',
        created_at TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS ix_event_book ON events(book_id, kind);
    CREATE INDEX IF NOT EXISTS ix_event_day ON events(day);
    """)


def _v4(c):
    """1.16：阅读页插屏广告字段。"""
    _add(c, "ads", "media_type", "TEXT DEFAULT 'image'")
    _add(c, "ads", "seconds", "INTEGER DEFAULT 5")
    _add(c, "ads", "skip_after", "INTEGER DEFAULT 5")

def _v5(c):
    """1.17：广告播放权重。"""
    _add(c, "ads", "weight", "INTEGER DEFAULT 1")


def _v6(c):
    """1.18：读者/作者角色与作者投稿审核。"""
    _add(c, "users", "role", "TEXT DEFAULT 'reader'")
    _add(c, "books", "review_status", "TEXT DEFAULT 'approved'")
    # 老库里已经有书的自建用户，直接认定为作者，避免升级后失去“我的书库”
    c.execute("UPDATE users SET role='author' WHERE id IN (SELECT owner_id FROM books WHERE owner_id>0)")
    # 老书默认已审核，避免升级后全部从前台消失
    c.execute("UPDATE books SET review_status='approved' WHERE review_status IS NULL OR review_status=''")


def _v7(c):
    """1.18.2：阅读插屏默认改为每 20 页一次（仅迁移旧默认值 6，保留用户主动设置的其它值）。"""
    row = c.execute("SELECT value FROM settings WHERE key='ad_inter_every'").fetchone()
    if row and str(row[0] or '').strip() == '6':
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('ad_inter_every','20')")


def _v8(c):
    """1.19：应用改名「星空书城」，老库里的默认站点名同步改掉。"""
    row = c.execute("SELECT value FROM settings WHERE key='site_name'").fetchone()
    if row and str(row[0] or '').strip() == '番茄书城':
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('site_name','星空书城')")


MIGRATIONS = [(1, "基础字段", _v1), (2, "定时发布与搜索", _v2), (3, "行为事件", _v3), (4, "阅读插屏广告", _v4), (5, "广告播放权重", _v5), (6, "作者角色与投稿审核", _v6), (7, "阅读插屏免广告时长", _v7), (8, "应用改名星空书城", _v8)]


def apply_migrations(c):
    c.execute("""CREATE TABLE IF NOT EXISTS schema_migrations(
        version INTEGER PRIMARY KEY,
        name TEXT DEFAULT '',
        applied_at TEXT DEFAULT ''
    )""")
    done = {r[0] for r in c.execute("SELECT version FROM schema_migrations").fetchall()}
    for ver, name, fn in MIGRATIONS:
        if ver in done:
            continue
        fn(c)
        c.execute("INSERT OR REPLACE INTO schema_migrations(version,name,applied_at) VALUES(?,?,datetime('now','localtime'))",
                  (ver, name))
    c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
