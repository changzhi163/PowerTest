# 问题与解决记录

## 2026-07-20 初始开发

### 1. build_exe.py 中文注释导致 UnicodeEncodeError
- **现象**: `UnicodeEncodeError: 'gbk' codec can't encode character`
- **原因**: Windows 控制台默认 GBK 编码，Python print 输出 ✓ ✗ 等 Unicode 字符失败
- **修复**: 全部 print 改为 ASCII 安全的 `[OK]` / `[SUCCESS]` / `[MISSING]` 等
- **教训**: Windows 下 print 避免非 ASCII 字符，或用 `sys.stdout.reconfigure(encoding='utf-8')`

---

## GUI & 界面

### 2. ttk.Notebook 标签页按钮太小
- **现象**: 默认的 ttk.Notebook 标签按钮字体小、间距窄，不够醒目
- **原因**: ttk.Notebook 在不同 Windows 版本和主题下渲染效果不一致
- **修复**: 参考 AutoTest01 改用自定义 Frame + Label 标签页按钮：
  - Frame 外层 bg=#d0d0d0 模拟边框 (padx=1, pady=1)
  - Label: font=FONT_TAB (12pt bold), padx=18, pady=7
  - 选中态高亮 (bg=TAB_COLORS[key], fg=#fff)
  - 未选中态灰色 (bg=#e8e8e8, fg=#555)
  - 内容切换用 pack()/pack_forget()
- **教训**: ttk 组件在不同系统上表现不一致，关键 UI 用原生 tk 组件更可控

### 3. ttk.Scrollbar 报 bg/relief 参数错误
- **现象**: `_tkinter.TclError: unknown option "-bg"` 或 `unknown option "-relief"`
- **原因**: ttk.Scrollbar 不支持 bg 和 relief 参数，这些是 tk.Scrollbar 的参数
- **修复**: 去掉 ttk.Scrollbar 的 bg 和 relief 参数

---

## 打包 & 部署

### 4. EXE 打包后被占用无法覆盖
- **现象**: 上次运行的 DCSourceControl.exe 进程未退出，打包时报 PermissionError
- **修复**: `build_exe.py` 中检测到 EXE 被占用时：
  1. 先 taskkill /F 终止进程
  2. 如果仍被占用，重命名为 `DCSourceControl_old.exe` 后删除
  3. 再执行 PyInstaller 打包
- **教训**: Windows 下 EXE 退出有延迟，打包前需要确保旧文件可删除

### 5. EXE 体积 12.4MB
- **构成**: Python 3.14 + tkinter + pyserial + pyvisa + 应用代码
- **优化措施**: 排除无关大型模块 (numpy, matplotlib, selenium, paramiko, PIL, cv2, pandas, scipy, docx)
- **效果**: 12.4MB (远低于 <20MB 目标)

---

## 统计

| 类别 | 数量 |
|------|------|
| 打包 & 部署 | 2 |
| GUI & 界面 | 2 |
| **总计** | **4** |
