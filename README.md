# 세계 속보 (개인용)

미국·일본·유럽·중국·중동 주요 매체의 최근 24시간 소식을 모아
같은 사건은 하나로 묶고, 한국어로 번역해 보여주는 개인용 웹앱입니다.
기사 본문은 가져오지 않고 **제목과 원문 링크만** 보여줍니다.

- `collector/collect.py` — 30분마다 GitHub Actions에서 실행: 수집 → 스포츠·비기사 제외 → 같은 사건 묶기 → 번역 → `docs/data/*.json`
- `collector/feeds.json` — 지역별 매체 목록 (추가·삭제는 여기서)
- `docs/` — 웹앱 화면 (GitHub Pages로 배포, 검색 엔진 노출 차단)
- `.github/workflows/update.yml` — 30분마다 자동 실행·배포
- `.github/workflows/keepalive.yml` — 60일 무활동 시 예약 실행이 멈추지 않도록 월 1회 빈 커밋

수동 실행:
- 웹앱의 **⚡ 지금 수집** 버튼 (처음 한 번 GitHub 키 등록 필요, 길게 누르면 키 변경·삭제)
- 또는 저장소 **Actions → news-update → Run workflow**

번역: 제목 언어(영·독·불·스·이·일·중·아랍 등)를 구분해 언어별로 번역하고,
덜 번역된 결과(원문이 많이 남은 것)는 버리고 한 줄씩 다시 번역합니다.
