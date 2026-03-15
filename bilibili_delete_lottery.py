# -*- coding: utf-8 -*-
"""
B站抽奖动态删除脚本 v4
修复：
  1. 改用动态ID（data-id / bili-dyn-id属性）追踪，避免坐标变化导致重复/遗漏
  2. 点击三点按钮后等待菜单内容懒加载完成，再查找"删除"选项
  3. 删除后重新获取卡片列表（避免DOM变化导致旧引用失效）
  4. 加大滚动耐心，支持1000+条动态翻到底
"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import asyncio, os, re, tempfile, shutil
from datetime import datetime, timedelta
import calendar
from playwright.async_api import async_playwright, TimeoutError as PWTimeout

# ══════════════════════════════════════════════════════════════
#  ★ 可配置参数
# ══════════════════════════════════════════════════════════════

# 删除多少个月前的抽奖动态（默认 2 个月）
DELETE_BEFORE_MONTHS = 2

# 抽奖动态识别关键词（动态文本含有任意一个即视为抽奖动态）
LOTTERY_KEYWORDS = [
    "抽奖",
    "转发抽",
    "参与抽",
    "抽一个",
    "抽两个",
    "免费领",
    "中奖",
    "开奖",
]

# ══════════════════════════════════════════════════════════════


def get_cutoff_date(months: int) -> datetime:
    now = datetime.now()
    month = now.month - months
    year = now.year
    while month <= 0:
        month += 12
        year -= 1
    try:
        return now.replace(year=year, month=month)
    except ValueError:
        last_day = calendar.monthrange(year, month)[1]
        return now.replace(year=year, month=month, day=last_day)


def parse_dyn_date(text: str) -> datetime | None:
    now = datetime.now()
    # YYYY年MM月DD日（含附加信息，如"2023年03月12日 · 投稿了文章"）
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", text)
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    # MM月DD日（当年）
    m = re.search(r"(\d{1,2})月(\d{1,2})日", text)
    if m:
        return datetime(now.year, int(m.group(1)), int(m.group(2)))
    if "昨天" in text:
        return now - timedelta(days=1)
    m = re.search(r"(\d+)天前", text)
    if m:
        return now - timedelta(days=int(m.group(1)))
    if re.search(r"\d+小时前|\d+分钟前|刚刚", text):
        return now
    return None


def is_old_lottery(card_text: str, cutoff: datetime) -> tuple[bool, str]:
    hit_kw = next((kw for kw in LOTTERY_KEYWORDS if kw in card_text), None)
    if not hit_kw:
        return False, ""
    dyn_date = parse_dyn_date(card_text)
    if dyn_date is None:
        return False, f"含关键词 {hit_kw!r} 但无法解析日期，跳过"
    if dyn_date < cutoff:
        return True, f"含 {hit_kw!r}，发布于 {dyn_date.strftime('%Y-%m-%d')}，早于截止日 {cutoff.strftime('%Y-%m-%d')}"
    return False, ""


# ──────────────────────────────────────────────────────────────
#  核心删除流程（每次处理单张卡片）
# ──────────────────────────────────────────────────────────────

async def delete_card(page, card) -> str:
    """
    对单张卡片执行删除操作。
    返回: 'ok' | 'no_btn' | 'no_menu' | 'no_confirm' | 'error:...'
    """
    try:
        # ── Step 1: 滚动卡片到视口中央，确保可交互 ──
        await card.scroll_into_view_if_needed()
        await asyncio.sleep(0.3)

        # ── Step 2: 悬浮触发三点按钮显示 ──
        await card.hover()
        await asyncio.sleep(0.5)

        # ── Step 3: 查找三点按钮 ──
        more_btn = await card.query_selector(".bili-dyn-more__btn")
        if not more_btn:
            more_btn = await card.query_selector(".bili-dyn-item__more")
        if not more_btn:
            return "no_btn"

        # ── Step 4: 点击三点按钮 ──
        await more_btn.click()
        await asyncio.sleep(0.3)

        # ── Step 5: 等待菜单内容加载（菜单项是 div 结构，不是 li）──
        # 等待 .bili-cascader-options__item-label 出现，最多等 3 秒
        try:
            await page.wait_for_selector(
                ".bili-cascader-options__item-label",
                state="visible",
                timeout=3000,
            )
        except PWTimeout:
            # 菜单没有出现，可能无删除权限
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.2)
            return "no_menu"

        # ── Step 6: 在菜单中查找"删除"项并点击 ──
        # B站菜单结构：.bili-cascader-options__item > .bili-cascader-options__item-custom > div > .bili-cascader-options__item-label
        deleted_via_menu = False

        # 优先用精确选择器：找到文字为"删除"的 label，点击其父级 item（更大的点击区域）
        labels = await page.query_selector_all(".bili-cascader-options__item-label")
        for label in labels:
            try:
                t = (await label.inner_text()).strip()
                if t == "删除" and await label.is_visible():
                    # 点击 label 本身（或尝试点击父 item）
                    item = await label.evaluate_handle(
                        "el => el.closest('.bili-cascader-options__item')"
                    )
                    if item:
                        await item.as_element().click()
                    else:
                        await label.click()
                    deleted_via_menu = True
                    break
            except Exception:
                pass

        if not deleted_via_menu:
            # 兜底：直接用 JS 找到含"删除"文字的可见元素并触发 click
            try:
                result = await page.evaluate("""
                    () => {
                        const labels = document.querySelectorAll('.bili-cascader-options__item-label');
                        for (const el of labels) {
                            if (el.textContent.trim() === '删除') {
                                const item = el.closest('.bili-cascader-options__item');
                                if (item) { item.click(); return 'item'; }
                                el.click();
                                return 'label';
                            }
                        }
                        return null;
                    }
                """)
                if result:
                    deleted_via_menu = True
            except Exception:
                pass

        if not deleted_via_menu:
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.2)
            return "no_menu"

        await asyncio.sleep(0.6)

        # ── Step 7: 等待并点击确认弹窗 ──
        try:
            await page.wait_for_selector(
                ".bili-modal__button.confirm",
                state="visible",
                timeout=4000,
            )
        except PWTimeout:
            pass

        confirmed = False
        for sel in [
            ".bili-modal__button.confirm.red",
            ".bili-modal__button.confirm",
            ".bili-modal__footer button.confirm",
            "button:has-text('确认删除')",
            "button:has-text('确认')",
            "button:has-text('确定')",
        ]:
            btn = await page.query_selector(sel)
            if btn and await btn.is_visible():
                await btn.click()
                confirmed = True
                break

        if confirmed:
            await asyncio.sleep(1.2)
            return "ok"
        else:
            # 关闭残留弹窗
            try:
                cancel = await page.query_selector(".bili-modal__button.cancel")
                if cancel and await cancel.is_visible():
                    await cancel.click()
            except Exception:
                pass
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.3)
            return "no_confirm"

    except Exception as e:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        await asyncio.sleep(0.3)
        return f"error:{e}"


# ──────────────────────────────────────────────────────────────
#  获取卡片唯一 ID
# ──────────────────────────────────────────────────────────────

async def get_card_id(card) -> str | None:
    """
    尝试从卡片元素上读取唯一 ID。
    B站动态卡片通常有 data-id 或其他唯一属性。
    若都没有则用时间文本 + 前50字文本拼接作为 key。
    """
    for attr in ["data-id", "id", "data-dyn-id"]:
        val = await card.get_attribute(attr)
        if val:
            return val

    # 备用：时间文本 + 内容前50字
    try:
        time_el = await card.query_selector(".bili-dyn-time")
        time_text = (await time_el.inner_text()).strip() if time_el else ""
        full_text = await card.inner_text()
        snippet = full_text.replace("\n", "").strip()[:50]
        return f"{time_text}||{snippet}"
    except Exception:
        return None


# ──────────────────────────────────────────────────────────────
#  主流程
# ──────────────────────────────────────────────────────────────

async def main():
    cutoff = get_cutoff_date(DELETE_BEFORE_MONTHS)

    print("=" * 60)
    print(f"B站抽奖动态删除工具 v4")
    print(f"策略：删除 {DELETE_BEFORE_MONTHS} 个月前（{cutoff.strftime('%Y-%m-%d')} 之前）")
    print(f"      且包含抽奖关键词的动态")
    print("=" * 60)

    tmp_dir = tempfile.mkdtemp(prefix="bili_chrome_")
    src_cookie = os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Cookies")
    dst_dir = os.path.join(tmp_dir, "Default")
    os.makedirs(dst_dir, exist_ok=True)
    if os.path.exists(src_cookie):
        try:
            shutil.copy2(src_cookie, os.path.join(dst_dir, "Cookies"))
            print("Cookie 已复制")
        except Exception as e:
            print(f"Cookie 复制失败（需手动登录）: {e}")

    async with async_playwright() as p:
        print("\n正在启动 Chrome...")
        try:
            browser = await p.chromium.launch_persistent_context(
                user_data_dir=tmp_dir,
                channel="chrome",
                headless=False,
                args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
                no_viewport=True,
                slow_mo=150,
            )
        except Exception as e:
            print(f"Chrome 启动失败，改用 Chromium: {e}")
            browser = await p.chromium.launch_persistent_context(
                user_data_dir=tmp_dir,
                headless=False,
                args=["--start-maximized"],
                no_viewport=True,
                slow_mo=150,
            )

        page = browser.pages[0] if browser.pages else await browser.new_page()
        await page.goto("https://www.bilibili.com", wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(2)

        cookies = await browser.cookies("https://www.bilibili.com")
        if not any(c["name"] == "SESSDATA" for c in cookies):
            print("\n[!] 请在浏览器中登录 B站，完成后按回车继续...")
            input("（登录完成后按回车）>>> ")
            await asyncio.sleep(2)

        await page.goto("https://space.bilibili.com", wait_until="networkidle", timeout=30000)
        await asyncio.sleep(3)
        uid_match = re.search(r"space\.bilibili\.com/(\d+)", page.url)
        uid = uid_match.group(1) if uid_match else None
        if uid:
            print(f"用户 UID: {uid}")
            await page.goto(
                f"https://space.bilibili.com/{uid}/dynamic",
                wait_until="networkidle",
                timeout=30000,
            )
        await asyncio.sleep(3)

        print(f"\n开始扫描动态（目标：{cutoff.strftime('%Y-%m-%d')} 之前的抽奖动态）")
        print("-" * 60)

        deleted_count = 0
        skipped_count = 0
        processed_ids: set[str] = set()
        no_new_streak = 0
        round_num = 0

        while no_new_streak < 10:
            round_num += 1

            # 获取当前所有卡片
            cards = await page.query_selector_all(".bili-dyn-list__item, .bili-dyn-item")
            if not cards:
                await page.evaluate("window.scrollBy(0, 1500)")
                await asyncio.sleep(2)
                no_new_streak += 1
                continue

            found_new_this_round = False
            i = 0
            while i < len(cards):
                card = cards[i]
                try:
                    card_id = await get_card_id(card)
                    if card_id is None or card_id in processed_ids:
                        i += 1
                        continue

                    processed_ids.add(card_id)
                    found_new_this_round = True

                    # 获取文本判断
                    text = await card.inner_text()
                    should_delete, reason = is_old_lottery(text, cutoff)

                    if not should_delete:
                        i += 1
                        continue

                    preview = text[:80].replace("\n", " ").strip()
                    print(f"\n[命中] {preview}")
                    print(f"       原因: {reason}")

                    result = await delete_card(page, card)

                    if result == "ok":
                        deleted_count += 1
                        print(f"       [OK] 删除成功！累计已删 {deleted_count} 条")
                        # 删除后重新获取卡片列表（DOM已变化）
                        await asyncio.sleep(0.5)
                        cards = await page.query_selector_all(".bili-dyn-list__item, .bili-dyn-item")
                        i = 0  # 从头扫（已处理的会被 processed_ids 过滤）
                        continue
                    elif result == "no_btn":
                        print(f"       [跳过] 未找到三点按钮")
                        skipped_count += 1
                    elif result == "no_menu":
                        print(f"       [跳过] 菜单中无删除选项（可能无权限）")
                        skipped_count += 1
                    elif result == "no_confirm":
                        print(f"       [跳过] 未找到确认按钮")
                        skipped_count += 1
                    else:
                        print(f"       [错误] {result}")
                        skipped_count += 1

                except Exception as e:
                    print(f"       [异常] {e}")
                    try:
                        await page.keyboard.press("Escape")
                    except Exception:
                        pass
                    await asyncio.sleep(0.5)

                i += 1

            # 滚动加载更多
            await page.evaluate("window.scrollBy(0, 1500)")
            await asyncio.sleep(2)

            if found_new_this_round:
                no_new_streak = 0
            else:
                no_new_streak += 1
                if no_new_streak >= 3:
                    print(f"  （连续 {no_new_streak} 轮无新内容，继续等待...）")

            # 检查是否到底
            for sel in [".no-more-dynamic", ".no-dynamic"]:
                el = await page.query_selector(sel)
                if el:
                    print("\n[已到底部] 动态列表扫描完毕。")
                    no_new_streak = 999
                    break
            try:
                el = await page.query_selector("text=没有更多了")
                if el:
                    print("\n[已到底部] 动态列表扫描完毕。")
                    no_new_streak = 999
            except Exception:
                pass

        print("\n" + "=" * 60)
        print(f"扫描完成：共删除 {deleted_count} 条 | 跳过/出错 {skipped_count} 条")
        print(f"共处理过 {len(processed_ids)} 条动态")
        print("=" * 60)

        print("\n浏览器保持打开，请检查结果。关闭浏览器窗口后程序退出。")
        try:
            await browser.wait_for_event("close", timeout=600000)
        except Exception:
            pass

    shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
