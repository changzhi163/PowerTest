# 开发工作流

## 分支策略

```
master          ← 稳定发布版本
  │
  └── YYYY-MM-DD  ← 每日开发分支 (当前: 2026-07-20)
        │
        ├── 日常迭代 → 定期合并回 master
        └── 发布时打 tag: vX.Y.Z
```

| 分支 | 用途 | 合并方向 |
|------|------|----------|
| `master` | 稳定版本，每次合并即发布 | 只从日期分支合入 |
| `YYYY-MM-DD` | 日常开发，功能迭代 | → 合入 master |

**规则：**
- 每天开始工作前从 `master` 创建日期分支
- 当天所有改动在日期分支上提交
- 功能稳定后合并回 `master` 并打 tag
- 不直接在 `master` 上改代码

---

## 提交规范

```
<type>: <subject>

<body>
```

| type | 含义 | 示例 |
|------|------|------|
| `feat` | 新功能 | `feat: DC电源自动化控制 v1.0` |
| `fix` | 修 bug | `fix: build_exe.py EXE占用时重命名` |
| `refactor` | 重构 | `refactor: GUI采用AutoTest01风格标签按钮` |
| `docs` | 文档 | `docs: 更新WORKFLOW.md` |
| `build` | 打包 | `build: EXE打包 12.4MB` |
| `chore` | 杂项 | `chore: 更新.gitignore` |

---

## 发布流程

### 日常开发

```
改代码 → git add . && git commit → python build_exe.py → EXE 输出到 dist/
```

### 正式发布

```
1. 确认功能稳定 → 更新 _version.py 中 __version__ (如 "1.0" → "1.1")
2. git add . && git commit -m "release: v1.1 发布"
3. git checkout master && git merge YYYY-MM-DD
4. git tag -a v1.1 -m "版本 1.1: <简要描述>"
5. python build_exe.py
6. git checkout YYYY-MM-DD
7. 将 _version.py 中 __version__ 改为下一个开发版本 "1.2"
```

---

## 日常操作速查

```bash
# 开始工作
git checkout master
git checkout -b 2026-07-21

# 工作中提交
git add .
git commit -m "feat: xxx功能描述"

# 打包 EXE
python build_exe.py

# 发布
git checkout master
git merge 2026-07-21
git tag -a v1.1 -m "版本说明"
python build_exe.py
git checkout 2026-07-21

# 回退 (如果改动不想要了)
git checkout -- <file>        # 单个文件回退
git reset --hard HEAD         # 全部回退到上次提交
```

---

## 项目结构

```
PowerTest/
├── main.py                  ← 程序入口
├── dc_source_gui.py         ← 主 GUI (tkinter，3 标签页)
├── dc_source_scpi.py        ← SCPI 通信抽象层 (4 种后端)
├── dc_source_config.py      ← 配置持久化 (JSON)
├── app_paths.py             ← 路径工具
├── _version.py              ← 版本号
├── build_exe.py             ← PyInstaller 打包脚本
├── requirements.txt         ← 依赖清单
│
├── dist/                    ← EXE 输出 (不入库)
│   └── DCSourceControl.exe
│
├── curves/                  ← 曲线文件 (不入库)
├── .gitignore
├── WORKFLOW.md
├── PROJECT_SKILL.md
└── ISSUES.md
```

---

## 版本历史

| 版本 | 日期 | 内容 |
|------|------|------|
| v1.0 | 2026-07-20 | 初始版本：4种连接后端 + 实时控制 + 供电曲线 + EXE 打包 |
