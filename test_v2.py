#!/usr/bin/env python3
"""shop-handover-ledger v2 검증 — 사무소 머리말 · 여러 호실 대장 목록(추가/전환/복제/삭제) · CSV/JSON 백업·복원.
결과: v2-results.json · 스크린샷: v2-shots/
"""
import json, csv, io, os, threading
from pathlib import Path
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
SHOTS = ROOT / 'v2-shots'; SHOTS.mkdir(exist_ok=True)
TMP = ROOT / '_verify_tmp'; TMP.mkdir(exist_ok=True)

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

srv = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(ROOT)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{srv.server_address[1]}/index.html'

checks = []
def check(name, ok, detail=''):
    checks.append({'name': name, 'pass': bool(ok), 'detail': str(detail)[:300]})
    print(('PASS ' if ok else 'FAIL ') + name + (' — ' + str(detail)[:160] if detail != '' else ''))

console_errors, page_errors, external = [], [], []
def hook(page):
    page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
    page.on('pageerror', lambda e: page_errors.append(str(e)))
    page.on('request', lambda r: external.append(r.url) if not r.url.startswith(('http://127.0.0.1', 'data:', 'blob:')) else None)

def txt(page, sel):
    return page.evaluate("(s) => (document.querySelector(s)?.textContent || '').trim()", sel)

def ls(page):
    return json.loads(page.evaluate("localStorage.getItem('shopHandoverLedger.v1')") or '{}')

def open_unit(page, name):
    """대장 카드가 현재가 아니면 '열기'를 누른다."""
    names = page.locator('.unit-card .unit-name').all_inner_texts()
    card = page.locator('.unit-card').nth(names.index(name))
    if 'is-current' not in (card.get_attribute('class') or ''):
        card.locator('[data-unit-act="open"]').click()
        page.wait_for_timeout(500)

with sync_playwright() as p:
    browser = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage'])
    ctx = browser.new_context(viewport={'width': 1440, 'height': 900}, locale='ko-KR', accept_downloads=True)
    page = ctx.new_page(); hook(page)
    page.goto(URL); page.wait_for_load_state('load'); page.wait_for_timeout(250)

    # ── 1. 사무소 정보 입력 ──
    check('사무소 정보 입력칸 3개 (사무소명·담당자·연락처)', page.locator('[data-office]').count() == 3, page.locator('[data-office]').count())
    check('초기 대장 목록 1개', page.locator('.unit-card').count() == 1 and txt(page, '#unitCount') == '대장 1개', txt(page, '#unitCount'))
    page.fill('[data-office="name"]', '가산공인중개사사무소')
    page.fill('[data-office="agent"]', '김중개')
    page.fill('[data-office="phone"]', '02-1234-5678')
    page.wait_for_timeout(400)
    d = ls(page)
    check('사무소 정보 localStorage 저장', d.get('office') == {'name': '가산공인중개사사무소', 'agent': '김중개', 'phone': '02-1234-5678'}, d.get('office'))
    check('저장 구조 v2 (units 배열)', d.get('v') == 2 and isinstance(d.get('units'), list) and len(d['units']) == 1, list(d.keys()))

    # ── 2. 데모 → 대장 목록 이름/메타 갱신 ──
    page.click('#demoBtn'); page.wait_for_timeout(500)
    page.locator('#unitList .unit-card').first.wait_for()
    check('데모 후 대장 이름 = 카페 모린', '카페 모린' in page.locator('.unit-card .unit-name').first.inner_text(), page.locator('.unit-card .unit-name').first.inner_text())
    meta = page.locator('.unit-card .unit-meta').first.inner_text()
    check('대장 메타 — 품목 14종 · 서명 2/3', '품목 14종' in meta and '서명 2/3' in meta, meta)

    # ── 3. 인쇄 머리말(사무소명/담당자/연락처) ──
    page.click('#previewBtn'); page.wait_for_timeout(500)
    sheet = page.locator('#printSheet').inner_text()
    check('대장 머리말 — 사무소명', '가산공인중개사사무소' in sheet and 'sheet-office' in page.locator('#printSheet').inner_html(), '')
    check('대장 머리말 — 담당자·연락처', '담당 김중개' in sheet and '02-1234-5678' in sheet, '')
    check('대장 머리말 위치 — 헤더 안', page.locator('#printSheet header.sheet-head .sheet-office').count() == 1, '')
    page.screenshot(path=str(SHOTS / 'desktop-sheet-office-header.png'))
    page.pdf(path=str(SHOTS / 'sheet-office-header.pdf'), format='A4', print_background=True)
    page.click('#sheetBack'); page.wait_for_timeout(300)

    # ── 4. 새 대장 추가 → 전환 ──
    page.click('#unitAdd'); page.wait_for_timeout(300)
    check('새 대장 추가 → 2개', page.locator('.unit-card').count() == 2 and txt(page, '#unitCount') == '대장 2개', txt(page, '#unitCount'))
    check('새 대장은 빈 상태', page.input_value('[data-shop="name"]') == '' and page.locator('#itemList .item-card').count() == 0, page.input_value('[data-shop="name"]'))
    check('새 대장에 사무소 정보 자동 채움(중개사무소)', page.input_value('[data-shop="brokerOffice"]') == '가산공인중개사사무소' and page.input_value('[data-shop="brokerName"]') == '김중개', page.input_value('[data-shop="brokerOffice"]'))
    page.fill('[data-shop="name"]', '역삼동 사무실 302호')
    page.fill('[data-shop="address"]', '서울 강남구 역삼동 100-1 302호')
    page.click('#catalog .chip'); page.wait_for_timeout(300)
    check('새 대장 품목 1종 추가', page.locator('#itemList .item-card').count() == 1, page.locator('#itemList .item-card').count())
    page.wait_for_timeout(500)

    # 전환: 카페 모린으로 되돌아가기
    open_unit(page, '카페 모린')
    check('전환 → 카페 모린 상호·품목 14종 복원', page.input_value('[data-shop="name"]') == '카페 모린' and page.locator('#itemList .item-card').count() == 14, page.input_value('[data-shop="name"]'))
    check('전환 후 현재 표시 카드 = 카페 모린', '카페 모린' in page.locator('.unit-card.is-current .unit-name').inner_text(), page.locator('.unit-card.is-current .unit-name').inner_text())

    # 전환: 새 대장으로 다시
    open_unit(page, '역삼동 사무실 302호')
    check('전환 → 역삼동 사무실 302호 (품목 1종)', page.input_value('[data-shop="name"]') == '역삼동 사무실 302호' and page.locator('#itemList .item-card').count() == 1, page.input_value('[data-shop="name"]'))
    page.locator('#sec-units').scroll_into_view_if_needed(); page.wait_for_timeout(200)
    page.screenshot(path=str(SHOTS / 'desktop-unit-list.png'))

    # ── 5. 복제 ──
    page.locator('.unit-card.is-current [data-unit-act="dup"]').click(); page.wait_for_timeout(400)
    # 복제본이 현재가 됨 (역삼동 ... (복사))
    check('복제 → 3개 · 이름 (복사)', page.locator('.unit-card').count() == 3 and page.input_value('[data-shop="name"]') == '역삼동 사무실 302호 (복사)', page.input_value('[data-shop="name"]'))
    check('복제본 품목 1종 유지', page.locator('#itemList .item-card').count() == 1, page.locator('#itemList .item-card').count())

    # ── 6. 삭제 (2단계 확인 모달) ──
    del_btn = page.locator('.unit-card.is-current [data-unit-act="del"]')
    del_btn.click(); page.wait_for_timeout(250)
    check('대장 삭제 확인 모달 표시', page.locator('#modalBack [data-act="ok"]').is_visible(), '')
    page.click('#modalBack [data-act="ok"]'); page.wait_for_timeout(500)
    check('삭제 후 2개 · 현재 대장은 다른 대장', page.locator('.unit-card').count() == 2 and page.locator('.unit-card.is-current').count() == 1, page.locator('.unit-card').count())

    # ── 7. reload 유지 ──
    page.reload(); page.wait_for_load_state('load'); page.wait_for_timeout(400)
    check('reload 후 대장 2개 · 사무소 정보 유지', page.locator('.unit-card').count() == 2 and page.input_value('[data-office="name"]') == '가산공인중개사사무소' and page.input_value('[data-office="agent"]') == '김중개', page.input_value('[data-office="name"]'))
    d = ls(page)
    check('reload 후 각 대장 데이터 분리 유지', len(d['units']) == 2 and sum(len(u['items']) for u in d['units']) == 15, [len(u['items']) for u in d['units']])

    # ── 8. CSV 내보내기 ──
    with page.expect_download() as dl1:
        page.locator('#csvUnits').scroll_into_view_if_needed(); page.click('#csvUnits')
    f1 = TMP / 'units.csv'; dl1.value.save_as(str(f1))
    rows1 = list(csv.reader(io.StringIO(f1.read_bytes().decode('utf-8-sig'))))
    check('호실 목록 CSV 파일명·헤더', dl1.value.suggested_filename.startswith('인수대장_호실목록_') and rows1[0][:3] == ['호실(상호)', '주소', '계약일'], rows1[0][:3])
    check('호실 목록 CSV 2행 (대장 2개)', len(rows1) == 3, len(rows1))
    cafe_row = [r for r in rows1[1:] if r[0] == '카페 모린']
    check('호실 목록 CSV — 카페 모린 14종·서명 2/3', bool(cafe_row) and cafe_row[0][6] == '14' and cafe_row[0][12] == '2/3', cafe_row[0][:8] if cafe_row else '')

    # 현재 대장을 카페 모린으로 전환 후 품목 CSV
    open_unit(page, '카페 모린')
    with page.expect_download() as dl2:
        page.click('#csvItems')
    f2 = TMP / 'items.csv'; dl2.value.save_as(str(f2))
    rows2 = list(csv.reader(io.StringIO(f2.read_bytes().decode('utf-8-sig'))))
    check('품목 CSV 파일명에 호실명', '카페_모린' in dl2.value.suggested_filename, dl2.value.suggested_filename)
    check('품목 CSV 헤더', rows2[0] == ['호실', '번호', '품목', '수량', '소유관계', '상태', '권리금 포함', '메모', '사진 수'], rows2[0])
    check('품목 CSV 14행 · 첫 행 호실명', len(rows2) == 15 and rows2[1][0] == '카페 모린' and rows2[1][2] != '', rows2[1][:4])

    # ── 9. JSON 백업(전체) → 초기화 → 복원 ──
    page.evaluate('window.scrollTo(0,0)'); page.wait_for_timeout(200)
    with page.expect_download() as dl3:
        page.locator('#backupBtn').scroll_into_view_if_needed(); page.click('#backupBtn')
    bk = TMP / 'backup_v2.json'; dl3.value.save_as(str(bk))
    b = json.loads(bk.read_text(encoding='utf-8'))
    check('JSON 백업 — v2 · 대장 2개 · 사무소 · 서명 포함', b.get('v') == 2 and len(b.get('units', [])) == 2 and b['office']['name'] == '가산공인중개사사무소' and all(u['signatures'][k]['data'] for k in ('transferor', 'transferee') for u in b['units'] if u['shop']['name'] == '카페 모린'), list(b.keys()))

    page.click('#resetBtn'); page.wait_for_timeout(300)
    page.click('#modalBack [data-act="ok"]'); page.wait_for_timeout(500)
    check('초기화 → 대장 1개 · 사무소 정보 비움', page.locator('.unit-card').count() == 1 and page.input_value('[data-office="name"]') == '' and page.input_value('[data-shop="name"]') == '', page.locator('.unit-card').count())

    page.locator('#restoreInput').set_input_files(str(bk)); page.wait_for_timeout(900)
    check('백업 복원 → 대장 2개 복원', page.locator('.unit-card').count() == 2, page.locator('.unit-card').count())
    check('백원 복원 → 사무소 정보 복원', page.input_value('[data-office="name"]') == '가산공인중개사사무소' and page.input_value('[data-office="phone"]') == '02-1234-5678', page.input_value('[data-office="name"]'))
    names = page.locator('.unit-card .unit-name').all_inner_texts()
    check('복원된 대장 이름 2개', sorted(names) == sorted(['카페 모린', '역삼동 사무실 302호']), names)
    open_unit(page, '카페 모린')
    check('복원 후 카페 모린 품목 14종·서명 2명', page.locator('#itemList .item-card').count() == 14 and page.locator('.sign-card.is-signed').count() == 2, page.locator('#itemList .item-card').count())

    # ── 10. 예전(v1) 단일 대장 백업 호환 ──
    v1 = {'v': 1, 'shop': {'name': '옛날 가게', 'address': '서울 어딘가', 'brokerOffice': '옛 사무소', 'brokerName': '박중개'}, 'items': [{'id': 'it1', 'name': '냉장고', 'qty': 1, 'ownership': 'mine', 'status': 'ok', 'included': True, 'photos': []}], 'meters': [], 'signatures': {}}
    v1f = TMP / 'backup_v1.json'; v1f.write_text(json.dumps(v1, ensure_ascii=False), encoding='utf-8')
    page.locator('#restoreInput').set_input_files(str(v1f)); page.wait_for_timeout(400)
    if page.locator('#modalBack [data-act="ok"]').is_visible():
        page.click('#modalBack [data-act="ok"]'); page.wait_for_timeout(500)
    check('v1 단일 백업 호환 — 1개 대장으로 불러오기', page.locator('.unit-card').count() == 1 and page.input_value('[data-shop="name"]') == '옛날 가게' and page.locator('#itemList .item-card').count() == 1, page.input_value('[data-shop="name"]'))
    check('v1 백업의 중개사무소 → 사무소 정보로 승계', page.input_value('[data-office="name"]') == '옛 사무소' and page.input_value('[data-shop="brokerName"]') == '박중개', page.input_value('[data-office="name"]'))

    ov = page.evaluate('document.documentElement.scrollWidth - window.innerWidth')
    check('데스크톱 가로 넘침 0', ov <= 0, ov)
    ctx.close()

    # ── 모바일 390 ──
    mctx = browser.new_context(viewport={'width': 390, 'height': 844}, locale='ko-KR', is_mobile=True, has_touch=True)
    mp = mctx.new_page(); hook(mp)
    mp.goto(URL); mp.wait_for_load_state('load'); mp.wait_for_timeout(300)
    mp.fill('[data-office="name"]', '가산공인중개사사무소'); mp.fill('[data-office="agent"]', '김중개'); mp.fill('[data-office="phone"]', '02-1234-5678')
    mp.click('#heroDemo'); mp.wait_for_timeout(400)
    if mp.locator('#modalBack [data-act="ok"]').is_visible():
        mp.click('#modalBack [data-act="ok"]'); mp.wait_for_timeout(500)
    mp.click('#unitAdd'); mp.wait_for_timeout(300)
    mp.locator('#sec-units').scroll_into_view_if_needed(); mp.wait_for_timeout(250)
    mov = mp.evaluate('document.documentElement.scrollWidth - window.innerWidth')
    check('모바일 가로 넘침 0 (호실 목록)', mov <= 0, mov)
    for i in range(mp.locator('.unit-card').count()):
        bx = mp.locator('.unit-card').nth(i).bounding_box()
        if not (bx and bx['x'] >= -0.5 and bx['x'] + bx['width'] <= 390.5):
            check(f'모바일 대장 카드 {i} 뷰포트 안', False, bx); break
    else:
        check('모바일 대장 카드 모두 뷰포트 안', True)
    mp.screenshot(path=str(SHOTS / 'mobile-unit-list.png'))
    h = mp.locator('#unitAdd').bounding_box()['height']
    check('모바일 새 대장 버튼 터치 높이 ≥ 44px', h >= 44, h)
    # 모바일 미리보기 머리말
    open_unit(mp, '카페 모린')
    mp.click('#previewBtn'); mp.wait_for_timeout(500)
    msheet = mp.locator('#printSheet').inner_text()
    check('모바일 대장에 사무소 머리말', '가산공인중개사사무소' in msheet and '담당 김중개' in msheet, '')
    mo = mp.evaluate('document.documentElement.scrollWidth - window.innerWidth')
    check('모바일 미리보기 가로 넘침 0', mo <= 0, mo)
    mp.screenshot(path=str(SHOTS / 'mobile-sheet-office.png'))
    mctx.close()
    browser.close()

srv.shutdown()
check('콘솔 에러 0', len(console_errors) == 0, console_errors[:3])
check('페이지 에러 0', len(page_errors) == 0, page_errors[:3])
check('외부 요청 0 (로컬 서버 제외)', len(external) == 0, external[:3])

passed = sum(1 for c in checks if c['pass'])
out = {'total': len(checks), 'passed': passed, 'failed': len(checks) - passed, 'checks': checks,
       'console_errors': console_errors, 'page_errors': page_errors, 'external_requests': external}
(ROOT / 'v2-results.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
print(f"\n=== v2 {passed}/{len(checks)} PASS · FAIL {len(checks)-passed} ===")
