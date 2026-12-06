// 보이는 글자 훑기 — 실제 앱(기본 빌드)의 모든 화면에서 피벗 전 낱말을 찾는다 (ADR-016).
//   비회원 · 회원 × 모바일 · 데스크톱: 시작 → 문서 → 예시 서류 점검 → 서류 넣기 → 용어 탭(내 서류 · 시트 · 찾기 · 전체 사전의 분야마다)
//   → 기한 → 로그인 · 회원가입 · 비밀번호 찾기 → 설정 · 요금 안내 · 알림 → 마이페이지 → 빠른 입력
//   옛 화면 12곳으로 억지로 가 보기(go) · 딥링크(?go= · ?action= · /admin/verify) → 모두 용어 탭이어야 한다
//   데모 무대(?demo=1): 자동 재생 내내 보이는 글자와 거친 화면
//   영어(기기 언어 en-US): 시작 → 예시 서류 → 펼친 결과 → 용어·설정·기한 — 사전에 없어 한국어로 남은 말이 0이어야 한다 (유저테스트 2026-11-28)
// 화면의 innerText + aria-label · title · placeholder · alt + 탭 제목을 본다. 한 군데라도 걸리면 종료 코드 1.
// 실행: BASE=http://<서버IP>:5173 node e2e/sweep.mjs   (playwright 패키지·chromium 필요 — smoke.mjs 와 같다. 회원 2명과 데모 계정 1개를 새로 만든다)
import { chromium } from 'playwright';
const BASE = process.env.BASE || 'http://localhost:5173';
const OLD = /조직|온보딩|새로 들어온|합류|개발팀|영업팀|개발자|이직|신입|학습|퀴즈|코스|적응|MZ|꼰대|세대|아는 척|말 찾기|복습|레벨|채택|네이티브|신조어|번역|커뮤니티|Slang|슬랭|집단|질문함|단어 검증|연속일/g;
const OK = /다세대|전입세대|세대주|세대원|세대별|모르는 말 찾기/g; // 서류 용어(임대차)로 쓰이는 말 · 용어 탭의 찾기 칸
const seen = [];
const problems = [];
const browser = await chromium.launch();
const MOBILE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true, isMobile: true, locale: 'ko-KR', timezoneId: 'Asia/Seoul' };
const DESKTOP = { viewport: { width: 1360, height: 900 }, locale: 'ko-KR', timezoneId: 'Asia/Seoul' };
const visible = (page) => page.evaluate(() => {
  const attrs = [...document.querySelectorAll('[aria-label],[title],[placeholder],[alt]')].filter((e) => e.offsetParent !== null || e.getClientRects().length)
    .map((e) => [e.getAttribute('aria-label'), e.getAttribute('title'), e.getAttribute('placeholder'), e.getAttribute('alt')].filter(Boolean).join(' | ')).join('\n');
  return document.body.innerText + '\n' + attrs + '\n' + document.title;
});
function scan(name, raw) {
  const all = raw.replace(OK, '□');
  const hits = [];
  for (const m of all.matchAll(OLD)) hits.push(all.slice(Math.max(0, m.index - 22), m.index + 26).replace(/\s+/g, ' '));
  seen.push({ name, chars: all.length, hits });
  console.log((hits.length ? 'HIT ' : 'ok  ') + name.padEnd(48) + String(all.length).padStart(7) + '자' + (hits.length ? '  ← ' + [...new Set(hits)].slice(0, 5).join(' ‖ ') : ''));
}
async function grab(page, name) { await page.waitForTimeout(350); scan(name, await visible(page)); }
const tryClick = async (loc, ms = 2500) => { try { await loc.first().click({ timeout: ms }); return true; } catch { return false; } };
const state = (page) => page.evaluate(() => { const s = window.__alss.getState(); return { screen: s.screen, o1: s.o1, started: s.started, authed: !!s.tokens }; });
const nav = (page, tab) => page.locator(`[data-tab="${tab}"]`).first();

async function start(page, seg) {
  await page.goto(BASE);
  await page.getByRole('heading', { name: '어떤 서류를 읽으시나요?' }).waitFor({ timeout: 10000 });
  await grab(page, '시작 화면');
  await page.locator('#btnStart').click(); await page.locator('#startHint').waitFor(); await grab(page, '시작 화면(고르지 않고 시작하기)');
  await page.locator(`[data-segment="${seg}"]`).click(); await grab(page, '시작 화면(고른 뒤)');
  await page.locator('#btnStart').click();
  await page.getByRole('heading', { name: '문서', exact: true }).waitFor();
}
async function docsAndTerms(page, label, { samples }) {
  await grab(page, `${label} 문서 탭`);
  // 넣는 자리 옆의 한 줄 → '내 서류는 어떻게 되나요?' · 서명 전에 볼 것 · 다른 예시 (유저테스트 2026-11-28)
  if (await tryClick(page.locator('#addCard .privacy'))) { await grab(page, `${label} 내 서류는 어떻게 되나요?`); await tryClick(page.locator('.sheet [aria-label="닫기"]')); }
  if (await tryClick(page.locator('#btnGuide'))) { await page.locator('#guideList li').first().waitFor({ timeout: 8000 }).catch(() => {}); await grab(page, `${label} 서명 전에 볼 것`); await tryClick(page.locator('.sheet [aria-label="닫기"]')); }
  await tryClick(page.locator('#btnMoreSamples')); await grab(page, `${label} 문서 탭(다른 예시 펼침)`);
  await nav(page, 'terms').click();
  await page.getByRole('heading', { name: '용어' }).waitFor();
  await grab(page, `${label} 용어 탭(처음)`);
  await nav(page, 'docs').click();
  const codes = await page.locator('[data-sample]').evaluateAll((els) => [...new Set(els.map((e) => e.getAttribute('data-sample')))]);
  for (const code of samples ? codes : codes.slice(0, 1)) {
    await nav(page, 'docs').click();
    if (!(await page.locator(`[data-sample="${code}"]`).count())) await tryClick(page.locator('#btnMoreSamples'));
    await page.locator(`[data-sample="${code}"]`).first().click();
    // 점검 결과가 오거나, 체험 횟수를 다 써서 로그인 안내가 뜨거나
    const got = await page.waitForFunction(() => { const s = window.__alss.getState(); return document.querySelector('#doc #docSummary') ? 'doc' : s.loginSheet ? 'limit' : s.docError ? 'error' : ''; }, null, { timeout: 30000 }).then((h) => h.jsonValue());
    if (got !== 'doc') { await grab(page, `${label} 예시(${code}) → ${got === 'limit' ? '체험 횟수 안내' : '오류 안내'}`); await page.evaluate(() => window.__alss.getState().closeLoginSheet()); break; }
    await page.waitForFunction(() => window.__alss.getState().docAi !== 'loading', null, { timeout: 120000 }).catch(() => {});
    await grab(page, `${label} 점검 결과(${code})`);
    // 접힌 줄을 펴고 · 원문 전체 · 어떻게 찾았나요?
    await tryClick(page.locator('#btnMoreFindings'), 1000);
    const n = await page.locator('#doc .finding .f-head').count();
    for (let i = 0; i < n; i++) await page.locator('#doc .finding .f-head').nth(i).click().catch(() => {});
    await tryClick(page.locator('#btnFullText'), 1000);
    await grab(page, `${label} 점검 결과(${code}) · 펼침`);
    if (await tryClick(page.locator('#btnHow'), 1000)) { await grab(page, `${label} 어떻게 찾았나요?`); await tryClick(page.locator('.sheet [aria-label="닫기"]')); }
  }
  await nav(page, 'docs').click();
  if (await tryClick(page.locator('#docs .way[data-way="paste"]'))) {
    await page.getByRole('heading', { name: '서류 넣기' }).waitFor();
    await grab(page, `${label} 서류 넣기`);
    await page.locator('#btnAnalyze').click(); await page.locator('#analyzeHint').waitFor(); await grab(page, `${label} 서류 넣기(내용 없이 점검하기)`);
    await page.locator('#newOptsBtn').click(); await grab(page, `${label} 서류 넣기(문서 종류·설명 펼침)`);
  }
  await nav(page, 'terms').click();
  await page.locator('#terms .term-doc').first().waitFor({ timeout: 15000 });
  await grab(page, `${label} 용어 탭 · 내 서류`);
  if (await tryClick(page.locator('#terms .term-doc .termrow'))) { await page.locator('#termSheet').waitFor(); await grab(page, `${label} 용어 시트`); await tryClick(page.locator('#termSheet [aria-label="닫기"]')); }
  await page.locator('#termSearch').fill('보증금'); await grab(page, `${label} 용어 찾기(보증금)`);
  await page.locator('#termSearch').fill('개발자'); await page.waitForTimeout(300);
  console.log('    "개발자"를 찾으면 →', (await page.locator('#terms').innerText()).replace(/\s+/g, ' ').slice(-110));
  await page.locator('#termSearch').fill('');
  if (await tryClick(page.getByRole('tab', { name: /전체 사전/ }))) {
    await grab(page, `${label} 용어 탭 · 전체 사전`);
    for (const r of await page.getByRole('radio').allInnerTexts()) { await tryClick(page.getByRole('radio', { name: r.trim(), exact: true })); await grab(page, `${label} 전체 사전 · ${r.trim()}`); }
  }
}
async function settings(page, label) {
  await nav(page, 'settings').click();
  await page.getByRole('heading', { name: '설정' }).waitFor();
  await grab(page, `${label} 설정`);
  if (await tryClick(page.locator('#btnPricing'))) { await page.locator('#pricingSheet').waitFor(); await grab(page, `${label} 요금 안내`); await tryClick(page.locator('#pricingSheet [aria-label="닫기"]')); }
}
// 옛 화면으로 억지로 가 본다 — 어느 길이든 용어 탭으로 와야 한다
async function force(page, label) {
  const targets = ['onboarding-1', 'onboarding-2', 'lookup', 'translate', 'context', 'learn', 'dictionary', 'community-ask', 'community-answer', 'inbox', 'quiz', 'admin-verify'];
  const got = await page.evaluate((ts) => ts.map((t) => { const s = window.__alss.getState(); s.go('docs'); s.go(t); return [t, window.__alss.getState().screen]; }), targets);
  const bad = got.filter(([, sc]) => sc !== 'terms');
  console.log(`    ${label} 옛 화면 ${targets.length}곳으로 가 보기 → ` + (bad.length ? '뚫림: ' + JSON.stringify(bad) : '모두 용어 탭으로'));
  if (bad.length) problems.push(`${label}: 옛 화면으로 갈 수 있음 ${JSON.stringify(bad)}`);
  await grab(page, `${label} (옛 화면으로 가 본 뒤)`);
  for (const q of ['?go=learn', '?go=lookup', '?go=dictionary', '?action=start&kind=learn']) {
    await page.goto(BASE + '/' + q); await page.waitForTimeout(1800);
    const st = await state(page);
    const okScreen = ['terms', 'docs', 'login'].includes(st.screen);
    console.log(`    ${label} ${q} → ${st.screen}`); if (!okScreen) problems.push(`${label}: ${q} → ${st.screen}`);
    await grab(page, `${label} 딥링크 ${q}`);
  }
  await page.goto(BASE + '/admin/verify'); await page.waitForTimeout(1800);
  console.log(`    ${label} /admin/verify → ${(await state(page)).screen}`); await grab(page, `${label} 딥링크 /admin/verify`);
  if (!['terms', 'login'].includes((await state(page)).screen)) problems.push(`${label}: /admin/verify → ${(await state(page)).screen}`);
  await page.goto(BASE); await page.waitForTimeout(1500);
}

// ---------- 1. 비회원 ----------
for (const [label, opt, seg] of [['비회원·모바일', MOBILE, 'A'], ['비회원·데스크톱', DESKTOP, 'B']]) {
  const ctx = await browser.newContext(opt); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(String(e)));
  await start(page, seg);
  await docsAndTerms(page, label, { samples: true });
  await nav(page, 'deadlines').click(); await page.waitForTimeout(600);
  await grab(page, `${label} 기한 탭 → ${(await state(page)).screen}`);
  if ((await state(page)).screen === 'login') {
    if (await tryClick(page.getByRole('button', { name: '회원가입' }))) { await grab(page, `${label} 회원가입`); await tryClick(page.getByRole('button', { name: '뒤로' })); }
    if (await tryClick(page.getByRole('button', { name: '비밀번호 찾기' }))) { await grab(page, `${label} 비밀번호 찾기`); await page.evaluate(() => window.__alss.getState().go('login')); }
    await tryClick(page.getByRole('button', { name: '로그인 없이 둘러보기' }));
    await page.waitForTimeout(400);
  }
  await page.evaluate(() => window.__alss.getState().go('docs'));
  await settings(page, label);
  if (!opt.isMobile) { await page.keyboard.press('Control+k'); await grab(page, `${label} 빠른 입력(Ctrl+K)`); await page.keyboard.press('Escape'); }
  await force(page, label);
  if (errs.length) problems.push(`${label}: pageerror ${errs[0]}`);
  await ctx.close();
}

// ---------- 2. 회원 ----------
for (const [label, opt] of [['회원·모바일', MOBILE], ['회원·데스크톱', DESKTOP]]) {
  const ctx = await browser.newContext(opt); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(String(e)));
  await start(page, 'A');
  await page.getByRole('button', { name: '로그인' }).first().click();
  await grab(page, `${label} 로그인 화면`);
  await page.getByRole('button', { name: '회원가입' }).click();
  const email = `sweep-${Date.now()}-${opt.isMobile ? 'm' : 'd'}@test.local`;
  await page.getByLabel('이메일').fill(email);
  await page.getByLabel('비밀번호 (8자 이상)').fill('password123');
  await page.getByLabel('비밀번호 확인').fill('password123');
  await page.getByLabel('전체 동의').check();
  await page.getByRole('button', { name: '인증 메일 보내기' }).click();
  await page.getByRole('dialog', { name: '가입 완료' }).waitFor({ timeout: 15000 });
  await grab(page, `${label} 가입 완료`);
  await page.getByRole('button', { name: '시작하기' }).click();
  await page.getByRole('heading', { name: '문서', exact: true }).waitFor();
  await docsAndTerms(page, label, { samples: false });
  await nav(page, 'deadlines').click();
  await page.locator('#deadlineBand').waitFor({ timeout: 15000 });
  await grab(page, `${label} 기한 탭`);
  // 마이페이지 — 모바일: 앱바의 사람 아이콘 / 데스크톱: 사이드 내비게이션
  await nav(page, 'docs').click();
  await page.getByRole('button', { name: '마이페이지' }).first().click();
  await page.getByRole('heading', { name: '마이페이지' }).waitFor();
  await page.locator('#myNick').waitFor({ timeout: 10000 });
  await grab(page, `${label} 마이페이지`);
  console.log('    마이페이지 =', (await page.locator('#mypage').innerText()).replace(/\s+/g, ' ').slice(0, 160));
  await settings(page, label);
  if (await tryClick(page.getByRole('button', { name: /^알림/ }))) { await page.locator('#notiPanel').waitFor(); await grab(page, `${label} 설정 · 알림`); }
  if (await tryClick(page.getByRole('button', { name: /내 정보/ }))) { await page.getByRole('heading', { name: '마이페이지' }).waitFor(); await grab(page, `${label} 설정 → 내 정보`); }
  await force(page, label);
  if (errs.length) problems.push(`${label}: pageerror ${errs[0]}`);
  await ctx.close();
}

// ---------- 3. 데모 무대 (?demo=1) ----------
{
  const ctx = await browser.newContext(DESKTOP); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(BASE + '/?demo=1');
  await page.locator('#btnDemo').waitFor({ timeout: 10000 });
  await page.waitForTimeout(1800);
  await grab(page, '데모 무대(재생 전)');
  await page.locator('#btnDemo').click();
  const screens = []; const captions = []; let acc = '';
  const t0 = Date.now();
  while (Date.now() - t0 < 240000) {
    const snap = await page.evaluate(() => ({ sc: window.__alss.getState().screen, auto: window.__alss.getState().autoplay, cap: document.querySelector('#captionbar')?.textContent ?? '', text: document.body.innerText }));
    if (screens[screens.length - 1] !== snap.sc) screens.push(snap.sc);
    if (snap.cap && captions[captions.length - 1] !== snap.cap) captions.push(snap.cap);
    acc += '\n' + snap.text;
    if (!snap.auto && Date.now() - t0 > 4000) break;
    await page.waitForTimeout(300);
  }
  console.log('    데모 화면 순서 =', screens.join(' → '), `(${Math.round((Date.now() - t0) / 1000)}초)`);
  console.log('    데모 자막 =', captions.join(' / '));
  scan('데모 무대(자동 재생 내내)', [...new Set(acc.split('\n'))].join('\n'));
  await grab(page, '데모 무대(재생 뒤)');
  const st = await state(page);
  console.log('    데모 뒤 상태 =', JSON.stringify(st));
  const want = ['start', 'docs', 'doc', 'deadlines', 'terms'];
  if (!want.every((w) => screens.includes(w))) problems.push('데모가 거친 화면이 모자람: ' + screens.join(' → '));
  if (screens.some((s) => ['onboarding-1', 'onboarding-2', 'translate', 'lookup', 'learn', 'dictionary', 'context', 'community-ask'].includes(s))) problems.push('데모가 옛 화면을 거침: ' + screens.join(' → '));
  if (!captions.some((c) => c.includes('받은 서류, 위험과 기한까지 읽기'))) problems.push('데모 엔딩 자막이 없음');
  if (st.authed) problems.push('데모가 끝났는데 데모 계정으로 로그인된 채임');
  if (errs.length) problems.push(`데모: pageerror ${errs[0]}`);
  await ctx.close();
}
// ---------- 4. 영어로 (기기 언어 en-US) — 사전에 없어 한국어로 남은 말 (유저테스트 2026-11-28) ----------
{
  const ctx = await browser.newContext({ ...MOBILE, locale: 'en-US' }); const page = await ctx.newPage();
  const errs = []; page.on('pageerror', (e) => errs.push(String(e)));
  await page.goto(BASE);
  await page.getByRole('heading', { name: 'What kind of documents do you have?' }).waitFor({ timeout: 10000 });
  await page.locator('#btnStart').click(); await page.locator('#startHint').waitFor();
  await page.locator('[data-segment="A"]').click(); await page.locator('#btnStart').click();
  await page.getByRole('heading', { name: 'Documents', exact: true }).waitFor();
  await tryClick(page.locator('#addCard .privacy')); await tryClick(page.locator('.sheet [aria-label="Close"]'));
  await tryClick(page.locator('#btnGuide')); await page.waitForTimeout(800); await tryClick(page.locator('.sheet [aria-label="Close"]'));
  await page.locator('[data-sample="lease"]').first().click();
  await page.locator('#doc #docSummary').waitFor({ timeout: 30000 });
  await page.waitForFunction(() => window.__alss.getState().docAi !== 'loading', null, { timeout: 120000 }).catch(() => {});
  await tryClick(page.locator('#btnMoreFindings'), 1000);
  const n = await page.locator('#doc .finding .f-head').count();
  for (let i = 0; i < n; i++) await page.locator('#doc .finding .f-head').nth(i).click().catch(() => {});
  await tryClick(page.locator('#btnFullText'), 1000); await tryClick(page.locator('#fullText .tm'), 1000); await tryClick(page.locator('.sheet [aria-label="Close"]'));
  await tryClick(page.locator('#btnHow')); await tryClick(page.locator('.sheet [aria-label="Close"]'));
  await tryClick(page.locator('#doc .dl-row'));
  for (const t of ['terms', 'settings', 'deadlines']) { await nav(page, t).click(); await page.waitForTimeout(900); }
  await tryClick(page.getByRole('button', { name: 'Sign up' }));
  const miss = await page.evaluate(() => window.__alssI18n.misses());
  console.log(`${miss.length ? 'HIT ' : 'ok  '}영어 화면에서 사전에 없어 한국어로 남은 말 ${miss.length}개` + (miss.length ? '  ← ' + miss.slice(0, 6).join(' ‖ ') : ''));
  if (miss.length) problems.push('영어 화면에 한국어로 남은 말: ' + miss.slice(0, 6).join(' ‖ '));
  if (errs.length) problems.push(`영어: pageerror ${errs[0]}`);
  await ctx.close();
}
await browser.close();
const bad = seen.filter((s) => s.hits.length);
console.log(`\n화면 ${seen.length}개 · 글자 ${seen.reduce((a, s) => a + s.chars, 0)}자 · 피벗 전 낱말이 보인 화면 ${bad.length}개 · 그 밖의 문제 ${problems.length}건`);
for (const p of problems) console.log('  문제:', p);
process.exit(bad.length || problems.length ? 1 : 0);
