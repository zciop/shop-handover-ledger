#!/usr/bin/env python3
"""상가 시설·집기 인수대장 v0.1 — Playwright 검증 스크립트"""
import json
import math
import os
import sys
import threading
import time
import traceback
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

BUILD = Path(__file__).resolve().parent
SHOTS = Path(os.environ.get('SHOP_LEDGER_SHOTS', str(BUILD / '_verify_tmp' / 'shots')))
SHOTS.mkdir(parents=True, exist_ok=True)
TMP = BUILD / '_verify_tmp'
TMP.mkdir(exist_ok=True)

# ---- test photo (1600x1200, larger than the 640px resize target) ----
photo_path = TMP / 'test_photo_1600x1200.jpg'
if not photo_path.exists():
    im = Image.new('RGB', (1600, 1200))
    d = ImageDraw.Draw(im)
    for y in range(1200):
        d.line([(0, y), (1600, y)], fill=(255 - y // 8, 200 - y // 12, 140))
    d.rectangle([300, 300, 1300, 900], fill=(90, 70, 55))
    d.ellipse([600, 400, 1000, 800], fill=(220, 190, 150))
    im.save(photo_path, 'JPEG', quality=88)
print('test photo bytes:', photo_path.stat().st_size)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass


def start_server():
    handler = partial(QuietHandler, directory=str(BUILD))
    srv = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f'http://127.0.0.1:{srv.server_address[1]}/index.html'


results = {'checks': [], 'console_errors': [], 'failures': []}


def check(name, cond, detail=''):
    results['checks'].append((name, bool(cond), detail))
    print(('PASS' if cond else 'FAIL'), '-', name, ('| ' + detail) if detail else '')
    if not cond:
        results['failures'].append(name)


def attach_error_collectors(page, tag):
    def on_console(msg):
        if msg.type == 'error':
            results['console_errors'].append(f'[{tag}] console.error: {msg.text}')
    def on_pageerror(err):
        results['console_errors'].append(f'[{tag}] pageerror: {err}')
    page.on('console', on_console)
    page.on('pageerror', on_pageerror)


def shot(page, name, full=False, locator=None):
    p = SHOTS / name
    if locator is not None:
        locator.screenshot(path=str(p))
    else:
        page.screenshot(path=str(p), full_page=full)
    print('  shot ->', p)
    return p


def wait_toast_gone(page, timeout=6500):
    try:
        page.wait_for_function("document.getElementById('toast').hidden === true", timeout=timeout)
    except Exception:
        pass
    page.wait_for_timeout(120)


def sign_on_touch(page, cdp, role, wobble=1.0):
    """모바일 컨텍스트: CDP 터치 이벤트로 캔버스에 서명"""
    canvas = page.locator(f'.sign-card[data-role="{role}"] .sign-canvas')
    canvas.evaluate("el => el.scrollIntoView({block:'center'})")
    page.wait_for_timeout(350)
    box = canvas.bounding_box()
    x0 = box['x'] + box['width'] * 0.16
    y0 = box['y'] + box['height'] * 0.68
    x1 = box['x'] + box['width'] * 0.84
    y1 = box['y'] + box['height'] * 0.36
    pts = []
    n = 18
    for i in range(n + 1):
        t = i / n
        x = x0 + (x1 - x0) * t
        y = y0 + (y1 - y0) * t + math.sin(t * math.pi * 3) * box['height'] * 0.14 * wobble
        pts.append((x, y))
    cdp.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': pts[0][0], 'y': pts[0][1], 'id': 1}]})
    for (x, y) in pts[1:]:
        cdp.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': x, 'y': y, 'id': 1}]})
        page.wait_for_timeout(12)
    cdp.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    page.wait_for_timeout(250)


def sign_on(page, role, wobble=1.0):
    canvas = page.locator(f'.sign-card[data-role="{role}"] .sign-canvas')
    canvas.evaluate("el => el.scrollIntoView({block:'center'})")
    page.wait_for_timeout(300)
    box = canvas.bounding_box()
    x0 = box['x'] + box['width'] * 0.16
    y0 = box['y'] + box['height'] * 0.68
    x1 = box['x'] + box['width'] * 0.84
    y1 = box['y'] + box['height'] * 0.36
    page.mouse.move(x0, y0)
    page.mouse.down()
    n = 18
    for i in range(1, n + 1):
        t = i / n
        x = x0 + (x1 - x0) * t
        y = y0 + (y1 - y0) * t + math.sin(t * math.pi * 3) * box['height'] * 0.14 * wobble
        page.mouse.move(x, y, steps=1)
        page.wait_for_timeout(8)
    page.mouse.up()
    page.wait_for_timeout(200)


def run_desktop(browser, url):
    print('\n=== DESKTOP 1440x900 ===')
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, device_scale_factor=1)
    page = ctx.new_page()
    attach_error_collectors(page, 'desktop')
    page.goto(url, wait_until='load')
    page.wait_for_timeout(400)

    check('desktop: title', page.title() == '상가 시설·집기 인수대장', page.title())
    check('desktop: catalog has 30 presets', page.locator('#catalog .chip').count() == 30,
          str(page.locator('#catalog .chip').count()))
    check('desktop: 3 default meters', page.locator('#meterList .meter-card').count() == 3)
    check('desktop: 3 signature pads', page.locator('#signGrid .sign-card').count() == 3)
    shot(page, '01-desktop-empty.png')

    # ---- demo load ----
    page.click('#heroDemo')
    page.wait_for_timeout(500)
    check('desktop: demo loads 14 items', page.locator('#itemList .item-card').count() == 14,
          str(page.locator('#itemList .item-card').count()))
    check('desktop: demo shop name filled', page.input_value('[data-shop="name"]') == '카페 모린')
    check('desktop: catalog chips marked added (14)',
          page.locator('#catalog .chip.added').count() == 14,
          str(page.locator('#catalog .chip.added').count()))
    wait_toast_gone(page)
    shot(page, '02-desktop-demo-top.png')

    # ---- catalog -> add '금고' ----
    gold_chip = page.locator('#catalog .chip', has_text='금고')
    gold_chip.scroll_into_view_if_needed()
    gold_chip.click()
    page.wait_for_timeout(700)
    check('desktop: chip adds item (15)', page.locator('#itemList .item-card').count() == 15)
    gold_card = page.locator('#itemList .item-card').nth(14)
    page.wait_for_timeout(300)
    shot(page, '03-desktop-item-new.png')

    # toggle ownership -> 렌탈·거래처 and status -> 점검 필요
    gold_id = gold_card.get_attribute('data-id')
    gold_card.locator('.seg-own .seg-btn[data-value="rental"]').click()
    gold_card.locator('.seg-status .seg-btn[data-value="check"]').click()
    page.wait_for_timeout(150)
    check('desktop: rental auto-sets 권리금 미포함',
          gold_card.locator('.switch').get_attribute('aria-checked') == 'false'
          and gold_card.locator('.switch-state').inner_text() == '미포함')
    # qty +
    gold_card.locator('.step-btn[data-step="1"]').click()
    check('desktop: qty stepper -> 2', gold_card.locator('.step-val').inner_text() == '2')

    # note
    gold_card.locator('.note-input').fill('2024년 구입 · 열쇠 2개 · 도어 경첩 조금 뻑뻑함')
    # photo upload via file input
    gold_card.locator('input.photo-file').set_input_files(str(photo_path))
    page.wait_for_timeout(1200)
    check('desktop: photo thumbnail added', gold_card.locator('.photo-thumb').count() == 1)
    stored = page.evaluate("localStorage.getItem('shopHandoverLedger.v1')")
    data = json.loads(stored)
    # v2: 저장 구조 { v:2, office, units:[{id, shop, items, ...}], currentId }
    cur_unit = [u for u in data['units'] if u['id'] == data.get('currentId')][0] if 'units' in data else data
    g_item = [it for it in cur_unit['items'] if it['id'] == gold_id][0]
    check('desktop: photo resized to <=640px', g_item['photos'][0].startswith('data:image/jpeg')
          and len(g_item['photos'][0]) < 200000, f"dataURL chars={len(g_item['photos'][0])}")
    gold_card.scroll_into_view_if_needed()
    page.wait_for_timeout(200)
    shot(page, '04-desktop-item-edited.png')
    shot(page, '05-desktop-item-card.png', locator=gold_card)

    # ---- custom item ----
    page.locator('#customInput').fill('업소용 제면기')
    page.locator('#customForm button[type="submit"]').click()
    page.wait_for_timeout(600)
    wait_toast_gone(page)
    check('desktop: custom item added (16)', page.locator('#itemList .item-card').count() == 16)
    custom_card = page.locator('#itemList .item-card').nth(15)
    check('desktop: custom item name editable',
          custom_card.locator('.item-name-edit').input_value() == '업소용 제면기')
    custom_card.locator('.item-name-edit').fill('업소용 제면기 (2구)')
    custom_card.locator('.seg-own .seg-btn[data-value="mine"]').click()
    page.wait_for_timeout(200)

    # ---- item tap/segmented already tested; verify status active classes ----
    check('desktop: active seg class reflects status',
          gold_card.locator('.seg-status .seg-btn[data-value="check"]').get_attribute('class').find('is-active') >= 0)

    # ---- catalog added chip click scrolls, no duplicate ----
    page.locator('#catalog .chip', has_text='냉장고').click()
    page.wait_for_timeout(400)
    check('desktop: tapping added chip does not duplicate', page.locator('#itemList .item-card').count() == 16)

    # ---- meters screenshot ----
    page.locator('#sec-meters').scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    usage_text = page.locator('#meterList .meter-card').nth(0).locator('.usage-box strong').inner_text()
    check('desktop: electric usage auto calc 232', usage_text == '232', usage_text)
    wait_toast_gone(page)
    shot(page, '06-desktop-meters.png')

    # add custom meter and check removal
    page.click('#meterAdd')
    page.wait_for_timeout(400)
    check('desktop: custom meter added (4)', page.locator('#meterList .meter-card').count() == 4)
    page.locator('#meterList .meter-card').nth(3).locator('.meter-remove').click()
    page.wait_for_timeout(300)
    check('desktop: custom meter removed (3)', page.locator('#meterList .meter-card').count() == 3)

    # ---- signature ----
    page.locator('#sec-sign').scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    check('desktop: broker unsigned before', '서명 전' in page.locator('.sign-card[data-role="broker"] .sign-status').inner_text())
    sign_on(page, 'broker', wobble=1.0)
    check('desktop: broker signed after drag', '서명됨' in page.locator('.sign-card[data-role="broker"] .sign-status').inner_text())
    check('desktop: signature clear button enabled', page.locator('.sign-card[data-role="broker"] .sign-clear').is_enabled())
    wait_toast_gone(page)
    shot(page, '07-desktop-signatures.png')

    # clear & re-sign
    page.locator('.sign-card[data-role="broker"] .sign-clear').click()
    page.wait_for_timeout(200)
    check('desktop: signature cleared', '서명 전' in page.locator('.sign-card[data-role="broker"] .sign-status').inner_text())
    sign_on(page, 'broker', wobble=0.8)
    check('desktop: re-signed', '서명됨' in page.locator('.sign-card[data-role="broker"] .sign-status').inner_text())

    # ---- persistence: reload ----
    page.wait_for_timeout(500)
    page.reload(wait_until='load')
    page.wait_for_timeout(600)
    check('desktop: reload keeps 16 items', page.locator('#itemList .item-card').count() == 16)
    check('desktop: reload keeps broker signature',
          '서명됨' in page.locator('.sign-card[data-role="broker"] .sign-status').inner_text())
    check('desktop: reload keeps shop name', page.input_value('[data-shop="name"]') == '카페 모린')
    check('desktop: reload keeps photo', page.locator('#itemList .item-card').nth(14).locator('.photo-thumb').count() == 1)

    # ---- preview ----
    page.click('#previewBtn')
    page.wait_for_timeout(600)
    check('desktop: preview mode on', page.evaluate("document.body.classList.contains('preview-mode')"))
    sheet_text = page.locator('#printSheet').inner_text()
    for needle in ['시설·집기 인수인계 대장', '카페 모린', '가산공인중개사사무소', '금고', '업소용 제면기 (2구)',
                   '소유관계별 합계', '공과금 · 계량기 검침', '현장 확인 및 서명', '기록 보조 문서']:
        check(f'desktop: sheet contains "{needle}"', needle in sheet_text)
    row_count = page.locator('#printSheet .item-table tbody tr').count()
    check('desktop: sheet has 16 item rows', row_count == 16, str(row_count))
    check('desktop: sheet has 3 sign boxes', page.locator('#printSheet .sign-box').count() == 3)
    check('desktop: sheet sign images (2 demo + 1 drawn)', page.locator('#printSheet .sign-box img').count() == 3,
          str(page.locator('#printSheet .sign-box img').count()))
    # summary numbers: mine 7 (+제면기=8), landlord 4, rental 4 (ice,pos,purifier,금고)
    sum_text = page.locator('#printSheet .sum-table').inner_text()
    check('desktop: summary includes totals row', '합계' in sum_text and '16종' in sum_text.replace(' ', ''),
          sum_text.replace('\n', ' | '))
    check('desktop: sheet photos rendered', page.locator('#printSheet img.p-img').count() == 5,
          str(page.locator('#printSheet img.p-img').count()))
    shot(page, '08-desktop-preview.png')

    # PDF via print CSS
    pdf_path = SHOTS / '인수대장_데모_인쇄.pdf'
    page.pdf(path=str(pdf_path), prefer_css_page_size=True, print_background=True)
    pdf_bytes = pdf_path.stat().st_size
    check('desktop: PDF generated', pdf_bytes > 30000, f'{pdf_bytes} bytes')
    import pymupdf
    doc = pymupdf.open(str(pdf_path))
    check('desktop: PDF pages >= 1', doc.page_count >= 1, f'{doc.page_count} pages')
    pdf_text = ''.join(p.get_text() for p in doc)
    check('desktop: PDF text has shop + item', '카페 모린' in pdf_text and '금고' in pdf_text)
    for i, pg in enumerate(doc):
        pix = pg.get_pixmap(dpi=130)
        out = SHOTS / f'09-desktop-print-p{i+1}.png'
        pix.save(str(out))
        print('  pdf page ->', out)
    doc.close()

    # print media emulation checks (layout only; A4 print itself is verified via the PDF pages above)
    page.emulate_media(media='print')
    page.wait_for_timeout(300)
    check('desktop print: app UI hidden', page.locator('.app-ui').evaluate("el => getComputedStyle(el).display") == 'none')
    check('desktop print: preview bar hidden', page.locator('.preview-bar').evaluate("el => getComputedStyle(el).display") == 'none')
    check('desktop print: sheet visible', page.locator('#printSheet').evaluate("el => getComputedStyle(el).display") != 'none')
    page.emulate_media(media='screen')
    page.click('#sheetBack')
    page.wait_for_timeout(300)
    check('desktop: back to editor', not page.evaluate("document.body.classList.contains('preview-mode')"))

    # ---- backup / reset / restore ----
    with page.expect_download() as dl_info:
        page.click('#backupBtn')
    dl = dl_info.value
    backup_path = TMP / 'backup_test.json'
    dl.save_as(str(backup_path))
    bdata = json.loads(backup_path.read_text(encoding='utf-8'))
    b_unit = ([u for u in bdata.get('units', []) if u['id'] == bdata.get('currentId')] or bdata.get('units') or [bdata])[0]
    check('desktop: backup JSON has 16 items + 3 sigs', len(b_unit['items']) == 16
          and all(b_unit['signatures'][k]['data'] for k in ('transferor','transferee','broker')),
          dl.suggested_filename)

    page.click('#resetBtn')
    page.wait_for_timeout(250)
    wait_toast_gone(page)
    check('desktop: reset confirm modal shown', page.locator('#modalBack [data-act="ok"]').is_visible())
    shot(page, '10-desktop-reset-modal.png')
    page.click('#modalBack [data-act="ok"]')
    page.wait_for_timeout(500)
    check('desktop: reset clears items', page.locator('#itemList .item-card').count() == 0)
    check('desktop: reset clears shop name', page.input_value('[data-shop="name"]') == '')
    check('desktop: reset clears signatures in editor', page.locator('.sign-card.is-signed').count() == 0
          and page.locator('.sign-card .sign-placeholder:visible').count() == 3)
    page.click('#previewBtn'); page.wait_for_timeout(400)
    empty_sheet = page.locator('#printSheet').inner_text()
    check('desktop: reset -> preview sheet empty', '등록된 품목이 없습니다.' in empty_sheet
          and page.locator('#printSheet .sign-box img').count() == 0)
    page.click('#sheetBack'); page.wait_for_timeout(250)

    page.locator('#restoreInput').set_input_files(str(backup_path))
    page.wait_for_timeout(900)
    check('desktop: restore brings 16 items back', page.locator('#itemList .item-card').count() == 16,
          str(page.locator('#itemList .item-card').count()))
    check('desktop: restore brings signatures back', page.locator('.sign-card.is-signed').count() == 3,
          str(page.locator('.sign-card.is-signed').count()))

    # 데모 덮어쓰기 확인 
    page.click('#demoBtn')
    page.wait_for_timeout(300)
    check('desktop: demo overwrite asks confirmation', page.locator('#modalBack [data-act="ok"]').is_visible())
    page.click('#modalBack [data-act="cancel"]')
    page.wait_for_timeout(300)
    check('desktop: demo cancel keeps 16 items', page.locator('#itemList .item-card').count() == 16)

    # 품목 빼기 되돌리기
    page.locator('#itemList .item-card').first.locator('.item-remove').click()
    page.wait_for_timeout(300)
    check('desktop: item removed -> 15', page.locator('#itemList .item-card').count() == 15)
    page.locator('#toast button').click()
    page.wait_for_timeout(300)
    check('desktop: undo restores 16', page.locator('#itemList .item-card').count() == 16)
    wait_toast_gone(page)

    # overflow check desktop
    ow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check('desktop: no horizontal overflow', ow <= 1, f'overflow={ow}px')

    ctx.close()


def run_mobile(browser, url):
    print('\n=== MOBILE 390x844 ===')
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2,
                              is_mobile=True, has_touch=True)
    page = ctx.new_page()
    attach_error_collectors(page, 'mobile')
    page.goto(url, wait_until='load')
    page.wait_for_timeout(400)
    shot(page, '11-mobile-empty.png')

    page.locator('#heroDemo').click()
    page.wait_for_timeout(600)
    check('mobile: demo loaded 14 items', page.locator('#itemList .item-card').count() == 14)
    wait_toast_gone(page)
    shot(page, '12-mobile-demo-top.png')

    ow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check('mobile: no horizontal overflow (top)', ow <= 1, f'overflow={ow}px')

    # catalog & first item
    page.locator('#catalog').scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    shot(page, '13-mobile-catalog.png')

    # tap catalog chip '금고'
    chip = page.locator('#catalog .chip', has_text='금고')
    chip.click()
    page.wait_for_timeout(800)
    gold = page.locator('#itemList .item-card').nth(14)
    check('mobile: tap chip adds item', page.locator('#itemList .item-card').count() == 15)
    gold.scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    wait_toast_gone(page)
    shot(page, '14-mobile-item-card.png', locator=gold)

    # tap seg buttons
    gold.locator('.seg-own .seg-btn[data-value="landlord"]').click()
    gold.locator('.seg-status .seg-btn[data-value="check"]').click()
    gold.locator('.note-input').fill('건물주 소유 · 퇴거 시 원상복구 대상')
    gold.locator('input.photo-file').set_input_files(str(photo_path))
    page.wait_for_timeout(1000)
    check('mobile: photo added', gold.locator('.photo-thumb').count() == 1)
    check('mobile: landlord switch off', gold.locator('.switch').get_attribute('aria-checked') == 'false')
    gold.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    shot(page, '15-mobile-item-edited.png', locator=gold)

    ow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check('mobile: no horizontal overflow (items)', ow <= 1, f'overflow={ow}px')

    # meters
    page.locator('#sec-meters').scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    shot(page, '16-mobile-meters.png')
    ow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check('mobile: no horizontal overflow (meters)', ow <= 1, f'overflow={ow}px')

    # signature (CDP touch drag)
    page.locator('#sec-sign').scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    cdp = ctx.new_cdp_session(page)
    sign_on_touch(page, cdp, 'broker', wobble=1.0)
    signed_txt = page.locator('.sign-card[data-role="broker"] .sign-status').inner_text()
    check('mobile: broker signed (touch)', '서명됨' in signed_txt, signed_txt)
    page.wait_for_timeout(200)
    shot(page, '17-mobile-signatures.png')
    cdp.detach()

    # preview (scaled A4)
    page.click('#previewBtn')
    page.wait_for_timeout(700)
    sheet_w = page.locator('#printSheet').bounding_box()['width'] if page.locator('#printSheet').bounding_box() else -1
    stage_box = page.locator('#sheetStage').bounding_box()
    check('mobile: preview scaled to fit width', stage_box is not None and stage_box['width'] <= 390,
          f"stage={stage_box['width'] if stage_box else None}, sheetBox={sheet_w}")
    check('mobile: preview sheet rendered', '카페 모린' in page.locator('#printSheet').inner_text())
    ow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check('mobile: no horizontal overflow (preview)', ow <= 1, f'overflow={ow}px')
    shot(page, '18-mobile-preview.png')

    # mobile print media check (layout only; A4 print is verified via PDF pages above)
    page.emulate_media(media='print')
    page.wait_for_timeout(300)
    check('mobile print: app UI hidden', page.locator('.app-ui').evaluate("el => getComputedStyle(el).display") == 'none')
    check('mobile print: sheet visible', page.locator('#printSheet').evaluate("el => getComputedStyle(el).display") != 'none')
    page.emulate_media(media='screen')
    page.click('#sheetBack')
    page.wait_for_timeout(300)
    check('mobile: back to editor', not page.evaluate("document.body.classList.contains('preview-mode')"))

    ctx.close()


def main():
    srv, url = start_server()
    print('serving', url)
    local_pw = BUILD / '.pw-browsers'
    if local_pw.exists():
        os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH', str(local_pw))
    with sync_playwright() as p:
        browser = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage'])
        try:
            run_desktop(browser, url)
            run_mobile(browser, url)
        except Exception:
            traceback.print_exc()
            results['failures'].append('EXCEPTION (see trace)')
        finally:
            browser.close()
            srv.shutdown()

    print('\n=== SUMMARY ===')
    print('checks:', len(results['checks']), 'failed:', len(results['failures']))
    print('console errors:', len(results['console_errors']))
    for e in results['console_errors']:
        print('  ', e)
    if results['failures']:
        print('FAILURES:')
        for f in results['failures']:
            print('  -', f)
    report = {
        'checks_total': len(results['checks']),
        'checks_failed': [f for f in results['failures']],
        'console_errors': results['console_errors'],
        'checks': [{'name': n, 'ok': ok, 'detail': d} for n, ok, d in results['checks']],
    }
    (BUILD / 'verify_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('report ->', BUILD / 'verify_report.json')
    return 0 if (not results['failures'] and not results['console_errors']) else 1


if __name__ == '__main__':
    sys.exit(main())
