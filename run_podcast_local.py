import asyncio
import os
import pathlib
import re
import sys

# Windows 터미널(cp949) 환경 출력 에러(UnicodeEncodeError) 방지
if sys.stdout is not None and hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if sys.stderr is not None and hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

from playwright.async_api import async_playwright

# 기존 generate_podcast.py 임포트 (동일한 폴더 기준)
import generate_podcast

STORAGE_DIR = pathlib.Path.home() / ".notebooklm"
STORAGE_PATH = STORAGE_DIR / "storage_state.json"
PROFILE_DIR = pathlib.Path.home() / ".chrome_podcast_profile"

# NotebookLM은 notebook.google.com으로 이전했다. 옛 도메인(notebooklm.google.com)은
# 301로 새 도메인에 넘어가므로, 옛 도메인 주소를 기다리면 로그인 상태와 상관없이
# 항상 시간 초과가 난다. (notebooklm_domain_patch.py 참고)
NOTEBOOK_URL = "https://notebook.google.com/"
NOTEBOOK_URL_PATTERN = re.compile(r"^https://notebook\.google\.com/")
# 로그인하지 않은 상태로 접속하면 로그인 화면이 아니라 같은 도메인의 소개 페이지
# (/trynow)로 간다. 도메인만 보면 로그아웃 상태도 통과하므로 이 경로는 제외한다.
LOGGED_OUT_PATH_PREFIX = "https://notebook.google.com/trynow"


def is_logged_in_url(url: str) -> bool:
    """로그인을 마치고 NotebookLM 안쪽 화면에 들어왔는지 주소로 판단한다."""
    return bool(NOTEBOOK_URL_PATTERN.search(url)) and not url.startswith(LOGGED_OUT_PATH_PREFIX)

async def ensure_fresh_session():
    """
    Persistent Chrome 프로필을 열어 구글 로그인을 유지하고, 
    가장 최신의 세션 쿠키를 storage_state.json으로 내보냅니다.
    이후 generate_podcast.py의 NotebookLMClient가 이 JSON을 읽어서 오디오를 생성합니다.
    """
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    
    print("\n" + "="*60)
    print("🤖 로컬 브라우저 프로필을 시작합니다.")
    print("처음 실행하시거나 로그아웃된 경우, 크롬 창에서 직접 로그인을 해주세요.")
    print("="*60)
    
    async with async_playwright() as p:
        # Persistent Context로 실행 (로그인 정보, 캐시 등을 하드에 저장)
        browser_context = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,  # 직접 로그인이 가능하도록 화면에 표시
            args=["--disable-blink-features=AutomationControlled"]
        )
        
        page = browser_context.pages[0] if browser_context.pages else await browser_context.new_page()
        
        print("🌍 NotebookLM으로 이동 중...")
        await page.goto(NOTEBOOK_URL, wait_until="domcontentloaded")
        
        print("⏳ 로딩 대기 중... (소개 페이지나 로그인 화면이 뜨면 직접 계정으로 로그인해 주세요.)")
        print("   로그인을 진행할 수 있도록 3분간 대기합니다...")

        try:
            # 소개 페이지(/trynow)나 로그인 화면(accounts.google.com)을 벗어나
            # NotebookLM 안쪽 화면에 들어올 때까지 대기 (3분 한도)
            # 로그인이 이미 되어 있으면 바로 패스됨.
            await page.wait_for_url(is_logged_in_url, timeout=180000)
            # 혹시 모를 내부 로그인 팝업 등을 위해 약간 더 대기
            await asyncio.sleep(5) 
            print("✅ NotebookLM 정상 접속 확인 완료.")
        except Exception as e:
            print("\n⚠️ 시간이 초과되었거나 다른 화면에 멈춰 있습니다.")
            print("로그인을 완전히 못 마쳤더라도 임시로 진행합니다.")
            
        print(f"💾 최신 세션(쿠키) 정보를 추출하여 저장합니다: {STORAGE_PATH}")
        await browser_context.storage_state(path=str(STORAGE_PATH))
        
        await browser_context.close()
        print("브라우저 종료 완료. 쿠키 갱신 성공!\n" + "="*60 + "\n")

async def main():
    # 1. 당일 게시 글부터 확인합니다. 글이 없으면 팟캐스트를 만들지 않으므로
    #    브라우저를 띄우고 로그인할 필요도 없습니다.
    posts_data = generate_podcast.get_today_posts_content()
    if not posts_data:
        print(f"[건너뜀] 당일({generate_podcast.get_kst_today()}) 게시 글이 없어 "
              f"세션 갱신과 팟캐스트 생성을 하지 않습니다.")
        return

    # 2. 봇 전용 크롬 프로필을 띄워 진짜 사람처럼 쿠키를 갱신합니다.
    await ensure_fresh_session()

    # 3. 갱신된 쿠키와 1에서 가져온 글로 원래 팟캐스트 코드를 실행합니다.
    print("🚀 기존 팟캐스트 자동화 코드를 실행합니다...")
    await generate_podcast.main(posts_data)

if __name__ == "__main__":
    asyncio.run(main())
