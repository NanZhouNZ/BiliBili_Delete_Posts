<div align="center">

# 🗑️ BiliBili_Delete_Posts

**批量清理 B 站个人动态的 Python 自动化脚本**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Playwright](https://img.shields.io/badge/Playwright-Automation-45ba4b?style=for-the-badge&logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-0078D4?style=for-the-badge&logo=windows&logoColor=white)](https://github.com)
[![License](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)

> 无需抓包 · 无需 API · 完全模拟真实用户操作

</div>

---

## 📦 脚本一览

| 脚本文件 | 功能 | 适用场景 |
|:---|:---|:---|
|  `bilibili_delete_lottery.py` | 删除**抽奖转发动态** | 清理多个月前参与的抽奖 |
|  `bilibili_delete_invalid.py` | 删除**失效转发动态** | 清理"源动态已删除"等 |

---

## 📋 目录

- [⚙️ 环境要求](#️-环境要求)
- [🚀 安装步骤](#-安装步骤)
- [📖 使用说明](#-使用说明)
  - [ 删除抽奖动态](#-删除抽奖动态)
  - [ 删除失效动态](#-删除失效动态)
- [🔧 可配置参数](#-可配置参数)
- [🔬 程序运行原理](#-程序运行原理)
- [❓ 常见问题](#-常见问题)
- [⚠️ 免责声明](#️-免责声明)

---

## ⚙️ 环境要求

| 依赖项 | 版本要求 | 说明 |
|:---|:---|:---|
| 🐍 Python | `3.10+` | 使用了 `tuple[bool, str]` 等新类型注解语法 |
| 🎭 Playwright | `1.40.0+` | 自动安装，见安装步骤 |
| 🌐 Google Chrome | 最新版 | 推荐；也可使用 Playwright 内置 Chromium |
| 💻 操作系统 | Windows（主要） | macOS/Linux 需手动登录，见常见问题 |

---

## 🚀 安装步骤

### 第一步：克隆仓库

```bash
git clone https://github.com/你的用户名/BiliBili_Delete_Posts.git
cd BiliBili_Delete_Posts
```

### 第二步：创建虚拟环境（推荐）

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

### 第三步：安装 Python 依赖

```bash
pip install -r requirements.txt
```

### 第四步：安装 Playwright 浏览器驱动

```bash
playwright install chromium
```

> [!TIP]
> 推荐使用本机 Chrome 以复用登录态（免扫码）。请确保 Chrome 已安装在默认路径：
> `C:\Program Files\Google\Chrome\Application\chrome.exe`

---

## 📖 使用说明

###  删除抽奖动态

> 适用于清理若干个月前转发的"转发抽奖"、"开奖"等动态

```bash
python bilibili_delete_lottery.py
```

**运行流程：**

```
① 启动浏览器 → 自动复用 Chrome Cookie（免登录）
② 若未登录 → 弹出浏览器等待手动登录，登录后按回车继续
③ 跳转个人动态页，向下滚动扫描所有动态
④ 命中抽奖关键词 + 时间早于截止日期 → 自动删除
⑤ 扫描到"没有更多了" → 停止，打印汇总结果
```

---

###  删除失效动态

> 适用于清理"源动态已被作者删除"、"原动态不可见"、"视频已失效"等动态

```bash
python bilibili_delete_invalid.py
```

**运行流程与上述一致：** 自动登录 → 跳转动态页 → 扫描 → 识别失效卡片 → 逐条删除 → 到底停止

> [!WARNING]
> 删除操作**不可逆**，运行前请确认你希望清理的动态范围。

---

## 🔧 可配置参数

两个脚本顶部均有 `★ 可配置参数` 区域，修改后重新运行即可生效。

###  `bilibili_delete_lottery.py`

```python
# ★ 可配置参数

# 删除多少个月前的抽奖动态（默认 2 个月）
DELETE_BEFORE_MONTHS = 2

# 抽奖动态识别关键词（含任意一个即视为抽奖动态）
LOTTERY_KEYWORDS = [
    "抽奖", "转发抽", "参与抽", "抽一个", "抽两个",
    "免费领", "中奖", "开奖",
]
```

###  `bilibili_delete_invalid.py`

```python
# ★ 可配置参数

# 是否删除"原动态已被作者删除"类型（默认开启）
DELETE_SOURCE_DELETED = True

# 是否删除"视频/内容已失效"类型（默认开启）
DELETE_CONTENT_INVALID = True

# 失效提示关键词（.dyn-none 元素内文字匹配）
INVALID_TEXT_KEYWORDS = [
    "源动态已被作者删除", "视频去哪了", "已失效", "已被删除", ...
]

# 全文兜底关键词（覆盖无 .dyn-none 的"原动态不可见"等情况）
FULLTEXT_KEYWORDS = [
    "原动态不可见", "动态不可见", "内容不可见", ...
]
```

---

## 🔬 程序运行原理

两个脚本均基于 **Playwright** 对 Chromium/Chrome 浏览器进行自动化控制，完整模拟用户的页面操作，**不涉及任何接口逆向或私有 API 调用**。

### 🏗️ 整体架构

```
程序启动
   │
   ├─ 🔐 复用/获取登录态（Cookie 复制 or 手动扫码）
   │
   ├─ 🌐 跳转个人动态页 (space.bilibili.com/{uid}/dynamic)
   │
   └─ 🔄 主扫描循环
         │
         ├─ 📄 获取当前页面所有动态卡片 (.bili-dyn-item)
         │
         ├─ 🔍 对每张卡片进行「识别」
         │      ├─  抽奖脚本：关键词匹配 + 日期解析
         │      └─  失效脚本：.dyn-none 元素 + 全文关键词双重识别
         │
         ├─ 🗑️ 对命中卡片执行「删除流程」
         │      ① hover 三点按钮 (.bili-dyn-more__btn)
         │      ② 点击三点按钮，等待菜单展开
         │      ③ 点击菜单中的「删除」选项
         │      ④ 等待确认弹窗，点击「确认」
         │
         ├─ 🔄 删除后重新获取卡片列表（DOM 已变化）
         │
         └─ ⬇️ 滚动加载更多，直到页面底部
```

### 🔑 关键技术细节

> [!NOTE]
> **登录态复用**：程序在临时目录下创建 Playwright 的用户数据目录，并尝试将本机 Chrome 的 `Cookies` 文件复制进去，从而实现**免扫码登录**。若复制失败或检测到未登录，会暂停等待用户手动登录。

> [!NOTE]
> **失效卡片识别**：B 站对失效内容统一使用 `.dyn-none` CSS 类进行占位渲染。脚本通过**双重策略**识别：优先检查该类名，若不存在则通过卡片全文关键词兜底，覆盖"原动态不可见"等边缘情况。

> [!NOTE]
> **三点按钮操作**：B 站的三点菜单按钮默认隐藏，仅在鼠标悬浮时显示。脚本直接对 `.bili-dyn-more__btn` 元素执行 `hover()`，精准激活按钮后再点击。支持 Playwright 原生点击 + JavaScript `click()` **双重保险**，并自动重试一次。

> [!NOTE]
> **防重复处理**：使用 `processed_ids` 集合记录已处理卡片的唯一 ID（优先读取 `data-id` / `data-dyn-id` 属性，降级到时间+内容摘要拼接），避免同一条动态被重复扫描或删除。

> [!NOTE]
> **到底检测**：监测 `.no-more-dynamic`、`.no-dynamic` 选择器以及"没有更多了"文字，连续多轮无新卡片时自动结束。

---

## ❓ 常见问题

<details>
<summary><b>🍎 macOS / Linux 系统能用吗？</b></summary>

可以，但需要稍作修改。Cookie 自动复制路径是 Windows 专属的。在 macOS/Linux 上运行时，Cookie 复制会失败并打印提示，程序会等待你手动在弹出的浏览器中扫码登录，登录后按回车继续即可，**功能完全正常**。

</details>

<details>
<summary><b>🔒 弹出的浏览器有没有账号安全风险？</b></summary>

没有。程序使用 Playwright 的持久化用户目录（`launch_persistent_context`），该目录在程序退出时会**自动删除**（`shutil.rmtree`）。程序本身不读取、不上传、不存储任何账号凭据，所有操作均在本地浏览器内完成。

</details>

<details>
<summary><b>⏭️ 运行后有些动态显示「跳过 - 未找到三点按钮」怎么办？</b></summary>

极少数卡片可能因 B 站 DOM 结构变化或加载超时导致按钮定位失败。程序会跳过这些卡片并继续扫描，最终在汇总中显示跳过数量，**手动删除跳过的动态即可**。

</details>

<details>
<summary><b>➕ 能支持新出现的失效类型吗？</b></summary>

可以。在 `bilibili_delete_invalid.py` 顶部的 `FULLTEXT_KEYWORDS` 列表中添加对应的提示文字即可，**无需改动其他代码**。

</details>

<details>
<summary><b>⚡ 运行速度能加快吗？</b></summary>

可以适当降低 `slow_mo` 参数（默认 `150` 毫秒）以及各 `asyncio.sleep()` 的等待时间，但过快可能导致菜单加载不及时而操作失败。**建议保持默认值**。

</details>

---

## ⚠️ 免责声明

> [!CAUTION]
> 请在使用前仔细阅读以下声明：
>
> - 📌 本项目**仅供学习和个人使用**，用于帮助用户管理自己账号下的动态内容。
> - 🚫 **删除操作不可逆**，请在运行前确认你希望删除的动态范围。
> - 🔒 本脚本**不存储、不上传任何账号信息**，所有数据均在本地处理。
> - 🔄 B 站页面结构可能随版本更新而变化，如遇脚本无法正常运行，欢迎提交 Issue 或 Pull Request。
> - 🚫 本项目与 B 站（哔哩哔哩）官方**无任何关联**，使用本脚本产生的一切后果由用户自行承担。
> - ❌ 请勿将本脚本用于任何**商业用途**或批量操控他人账号等违规行为。

---

## 📄 License

本项目基于 [MIT License](LICENSE) 开源发布 — 你可以自由使用、修改和分发，但需保留原始版权声明。

---

<div align="center">

for B站重度用户

⭐ 如果这个项目对你有帮助，欢迎点一个 Star！

</div>
