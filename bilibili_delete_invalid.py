# -*- coding: utf-8 -*-
"""
B站失效转发动态删除脚本
删除以下几类转发动态：
  1. 原动态已被作者删除（显示"源动态已被作者删除"）
  2. 转发的视频/内容已失效（显示"视频去哪了"等）
  3. 原动态不可见（显示"原动态不可见"等）

识别方式（双重策略）：
  A. 卡片内存在 .dyn-none 元素（B站对失效内容统一占位 class）
  B. 卡片文字包含预设关键词（兜底，覆盖无 .dyn-none 的情况）

删除流程：
  直接 hover 三点按钮（而非整个卡片）→ 点击 → 等菜单 → 点删除 → 确认弹窗
"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import asyncio, os, re, tempfile, shutil
from playwright.async_api import async_playwright, TimeoutError as PWTimeout

# ══════════════════════════════════════════════════════════════
#  ★ 可配置参数
# ══════════════════════════════════════════════════════════════

# 是否删除"原动态已被作者删除"类型（默认开启）
DELETE_SOURCE_DELETED = True

# 是否删除"视频/内容已失效"类型（默认开启）
DELETE_CONTENT_INVALID = True

# 失效内容的提示文字关键词（只要卡片内的 .dyn-none 文字包含其中之一，即认定为失效动态）
# 留空列表则只靠 .dyn-none 这个 class 判断（覆盖所有失效类型）
INVALID_TEXT_KEYWORDS = [
    "源动态已被作者删除",
    "原动态已被作者删除",
    "视频去哪了",
    "视频已失效",
    "该视频已失效",
    "稿件不存在",
    "内容不见了",
    "已失效",
    "已被删除",
]

# 仅靠卡片全文关键词识别（兜底策略：针对没有 .dyn-none 但有提示文字的情况）
# 例如"原动态不可见"——B站对该类型可能不渲染 .dyn-none
FULLTEXT_KEYWORDS = [
    "原动态不可见",
    "动态不可见",
    "该动态不可见",
    "内容不可见",
    "原动态已删除",
]

# ══════════════════════════════════════════════════════════════


def is_invalid_forward(card_text: str, has_dyn_none: bool) -> tuple[bool, str]:
    """
    判断一张卡片是否为"失效转发动态"。
    has_dyn_none: 该卡片内是否存在 .dyn-none 元素
    返回 (是否需要删除, 原因描述)
    """
    # 策略 A：有 .dyn-none 元素
    if has_dyn_none:
        # 若未配置关键词，只要有 .dyn-none 就删
        if not INVALID_TEXT_KEYWORDS:
            return True, "存在失效内容占位元素 (.dyn-none)"
        hit_kw = next((kw for kw in INVALID_TEXT_KEYWORDS if kw in card_text), None)
        if hit_kw:
            return True, f"失效提示(.dyn-none): {hit_kw!r}"
        # .dyn-none 存在但关键词未匹配，仍然删除（宽松模式）
        return True, "存在 .dyn-none 元素（失效占位）"

    # 策略 B：无 .dyn-none 但全文包含"不可见"等关键词
    hit_full = next((kw for kw in FULLTEXT_KEYWORDS if kw in card_text), None)
    if hit_full:
        return True, f"全文关键词匹配: {hit_full!r}"

    return False, ""


# ──────────────────────────────────────────────────────────────
#  核心删除流程（与抽奖删除脚本完全一致）
# ──────────────────────────────────────────────────────────────

async def delete_card(page, card) -> str:
    """
    对单张卡片执行删除操作。
    返回: 'ok' | 'no_btn' | 'no_menu' | 'no_confirm' | 'error:...'
    """
    try:
        # Step 1: 滚动到视口中央
        await card.scroll_into_view_if_needed()
        await asyncio.sleep(0.3)

        # Step 2: 找三点按钮（先找，再 hover 按钮本身）
        more_btn = await card.query_selector(".bili-dyn-more__btn")
        if not more_btn:
            more_btn = await card.query_selector(".bili-dyn-item__more")
        if not more_btn:
            # 再试一次：先 hover 整个卡片触发按钮出现，再找
            await card.hover()
            await asyncio.sleep(0.6)
            more_btn = await card.query_selector(".bili-dyn-more__btn")
            if not more_btn:
                more_btn = await card.query_selector(".bili-dyn-item__more")
        if not more_btn:
            return "no_btn"

        # Step 3: 直接 hover 三点按钮（确保按钮区域激活，而非 hover 卡片中央）
        await more_btn.scroll_into_view_if_needed()
        await more_btn.hover()
        await asyncio.sleep(0.5)

        # Step 4: 点击三点按钮（优先 Playwright click，失败则 JS 触发）
        clicked = False
        try:
            await more_btn.click()
            clicked = True
        except Exception:
            pass

        if not clicked:
            try:
                await more_btn.evaluate("el => el.click()")
                clicked = True
            except Exception:
                pass

        if not clicked:
            return "no_btn"

        await asyncio.sleep(0.4)

        # Step 5: 等待菜单内容加载（菜单项是 div 结构，不是 li）
        # 如果第一次没等到，再 hover+click 一次（有时第一次点击没触发展开）
        menu_visible = False
        for attempt in range(2):
            try:
                await page.wait_for_selector(
                    ".bili-cascader-options__item-label",
                    state="visible",
                    timeout=2500,
                )
                menu_visible = True
                break
            except PWTimeout:
                if attempt == 0:
                    # 重试：再次 hover 按钮并点击
                    try:
                        await more_btn.hover()
                        await asyncio.sleep(0.3)
                        await more_btn.click()
                        await asyncio.sleep(0.4)
                    except Exception:
                        try:
                            await more_btn.evaluate("el => el.click()")
                            await asyncio.sleep(0.4)
                        except Exception:
                            pass

        if not menu_visible:
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.2)
            return "no_menu"

        # Step 6: 找到"删除" label 并点击
        deleted_via_menu = False

        labels = await page.query_selector_all(".bili-cascader-options__item-label")
        for label in labels:
            try:
                t = (await label.inner_text()).strip()
                if t == "删除" and await label.is_visible():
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
            # 兜底：JS 直接触发点击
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

        # Step 7: 等待并点击确认弹窗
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
#  卡片唯一 ID（防重复处理）
# ──────────────────────────────────────────────────────────────

async def get_card_id(card) -> str | None:
    for attr in ["data-id", "id", "data-dyn-id"]:
        val = await card.get_attribute(attr)
        if val:
            return val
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
    print("=" * 60)
    print("B站失效转发动态删除工具")
    print(f"删除原动态已删除: {'开启' if DELETE_SOURCE_DELETED else '关闭'}")
    print(f"删除视频/内容失效: {'开启' if DELETE_CONTENT_INVALID else '关闭'}")
    print(f"识别依据: .dyn-none 元素 + 全文关键词双重识别（含'原动态不可见'等情况）")
    print("=" * 60)

    if not DELETE_SOURCE_DELETED and not DELETE_CONTENT_INVALID:
        print("[!] 两种类型都已关闭，无事可做。")
        return

    tmp_dir = tempfile.mkdtemp(prefix="bili_inv_")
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

        print("\n开始扫描动态（寻找失效转发动态）")
        print("-" * 60)

        deleted_count = 0
        skipped_count = 0
        processed_ids: set[str] = set()
        no_new_streak = 0

        while no_new_streak < 10:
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

                    # ── 双重识别策略 ──
                    # 策略A：卡片内是否存在 .dyn-none 元素
                    dyn_none_el = await card.query_selector(".dyn-none")
                    has_dyn_none = dyn_none_el is not None

                    # 策略B：无 .dyn-none 时，检查全文关键词（兜底，覆盖"原动态不可见"等）
                    card_text = await card.inner_text()

                    should_delete, reason = is_invalid_forward(card_text, has_dyn_none)
                    if not should_delete:
                        i += 1
                        continue

                    # 预览
                    if dyn_none_el:
                        dyn_none_text = (await dyn_none_el.inner_text()).strip()
                    else:
                        dyn_none_text = "(无 .dyn-none，全文匹配)"
                    preview = card_text[:60].replace("\n", " ").strip()
                    print(f"\n[命中] {preview}")
                    print(f"       失效提示: {dyn_none_text!r}")
                    print(f"       原因: {reason}")

                    result = await delete_card(page, card)

                    if result == "ok":
                        deleted_count += 1
                        print(f"       [OK] 删除成功！累计已删 {deleted_count} 条")
                        await asyncio.sleep(0.5)
                        # 删除后重新获取卡片列表
                        cards = await page.query_selector_all(".bili-dyn-list__item, .bili-dyn-item")
                        i = 0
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
