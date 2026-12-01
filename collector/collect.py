#!/usr/bin/env python3
"""G20 속보 수집기 (GitHub Actions에서 30분마다 실행).

G20 회원국(+EU·아프리카연합)의 대표 방송·신문·통신·금융 매체와 국회·국방 발표를 모아
  1) 스포츠·연예·문화·비기사 제외
  2) 같은 사건 묶기
  3) 속보(속보 표시·여러 매체 보도·국회/국방 발표)를 골라 최신순 50개
  4) 그 50개 헤드라인만 한국어로 번역 (번역은 cache에 저장해 재사용)
한 뒤 docs/data/g20.json 으로 저장한다. 폰의 웹앱은 이 파일만 읽는다.

표준 라이브러리만 사용:  python collector/collect.py
"""
import concurrent.futures as cf
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEEDS = os.path.join(ROOT, "collector", "feeds.json")
CACHE = os.path.join(ROOT, "collector", "cache", "translations.json")
OUT = os.path.join(ROOT, "docs", "data")

HOURS = 24            # 최근 24시간
SHOW = 50             # 화면에 보일 속보 수
PER_COUNTRY = 5       # 한 나라가 50개를 다 차지하지 않도록 나라별 최대 개수
GN = "https://news.google.com/rss/search?q={q}+when:1d&{lang}"
UA = "Mozilla/5.0 (Linux; Android 14) WorldNews/1.0"
ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.8"
TR_URL = "https://translate.googleapis.com/translate_a/single?client=gtx&dt=t&tl=ko&sl="

# ───────────────────────── 필터 규칙 ─────────────────────────
BREAKING_RE = re.compile(
    r"^\W*(breaking|just in|live|urgent|alert|developing)\b\s*(news)?\s*[:\-–—|]"
    r"|\bbreaking news\b|\blive updates?\b|\bdeveloping story\b|\bjust in\b(?! (time|case))"
    r"|速報|快讯|突发|快訊|突發|عاجل|eilmeldung|alerte info|última hora|ultim'ora|מבזק"
    r"|\[\s*(속보|긴급|1보)\s*\]|^\s*(속보|긴급)\s*[:\-–—|]", re.I)

SPORTS_RE = re.compile(
    r"\b(nfl|nba|nhl|mlb|mls|ncaa|wnba|wwe|ufc|pga|nascar|playoffs?|quarterback|qb|touchdowns?|field goal|"
    r"halftime|overtime|season finale|bowl game|rebounds|three-pointers?|homers?|hat trick|innings?|no\. \d+|bowl|"
    r"head coach|fired coach|sent off|premier league|la ?liga|\d-year (deal|contract)|\d+-season deal|contract with|"
    r"bowl eligibility|tds|blowout|football|basketball|baseball|hockey|soccer|availability report|heisman|postgame|"
    r"bundesliga|serie a|ligue 1|champions league|world cup|olympics?|grand slam|wimbledon|super bowl|world series|"
    r"stanley cup|march madness|final four|as coach|j\.?league|npb|sumo|ohtani|grand prix|formula 1|f1|tennis|golf|"
    r"marathon|figure skat\w*|rugby|cricket|boxing|volleyball|badminton|table tennis|striker|midfielder|goalkeeper|"
    r"match report|derby|fifa|uefa|afc cup|asian cup|cba league|csl|pitcher|slugger|ryder cup|draft pick|"
    r"rookie|nippon[- ]ham|yomiuri giants|hanshin|softbank hawks|samurai japan|b\.league|world baseball classic|"
    r"qualifying|pole position|podium|beats champion|title race|verstappen|hamilton|leclerc|norris|antonelli|"
    r"motogp|tour de france|ballon d'or|cfp|college football|big ten|big 12|sec championship|acc championship|"
    r"facemask|penalty kick|ejection|ejected|knee injury|acl|\d+-game|game-winning|win streak|losing streak|"
    r"playoff bid|bowl bid|transfer portal|recruit\w*|five-star|four-star|heupel|saban|kirby smart|ryan day|"
    r"chess|schach\w*|échecs|scacchi|ajedrez|grandmaster|mlbpa|nflpa|snooker|world aquatics|"
    r"swimming championships?|"
    # 스페인어·포르투갈어·이탈리아어·독일어·프랑스어·튀르키예어·인니어 스포츠
    r"fútbol|futbol|futbolistas?|futebol|jogador(es)?|goleador|delantero|entrenador|director técnico|"
    r"hinchas?|torcedores?|bombonera|boca juniors|river plate|racing club|"
    r"copa (libertadores|sudamericana|américa|do brasil|argentina|del rey|italia)|liga mx|brasileirão|"
    r"flamengo|corinthians|palmeiras|são paulo fc|santos fc|grêmio|"
    r"calcio|calciatore|allenatore|scudetto|fußball|fussball|bundesligist|trainerwechsel|"
    r"ligue des champions|maç|teknik direktör|süper lig|sepak ?bola|timnas|"
    r"tevez|messi|neymar|mbappé|mbappe|haaland)\b"
    r"|日本ハム|ドラフト|阪神|巨人軍|ソフトバンク.{0,3}(ホークス|監督)|侍ジャパン|Ｊリーグ|Jリーグ|五輪|選手権"
    r"|中超|国足|奥运|联赛|比赛|夺冠|球员|主教练|冠军|决赛|球队|进球|体育|\d+比\d+|女足|男足|狂胜|皇马|巴萨|英超|西甲|德甲|意甲"
    r"|選手|試合|優勝|フィギュア|スケート|エキシビション|Ｂリーグ|Bリーグ|ゴルフ|競馬|ラグビー|テニス|卓球|駅伝|"
    r"横綱|力士|大関|甲子園|プロ野球|メジャーリーグ|代表戦|なでしこ|スタメン|ベンチ入り|先発|戦力外|移籍|"
    r"W杯|ワールドカップ|日本代表|監督就任|引退試合"
    r"|مباراة|الدوري|منتخب|كأس العالم"
    r"|야구|축구|농구|배구|골프|KBO|K리그|프로야구|프로축구|홈런|득점|결승전|준결승|올림픽|월드컵|국가대표팀|e스포츠|"
    r"손흥민|이강인|김민재|이정후|김하성|류현진|오타니|감독 선임|투수|타자|골키퍼|챔피언스리그|프리미어리그|"
    r"\d+경기|\d+연승|\d+연패|\d+승\b|선두 질주|바둑|프로기사|씨름|체육|윈터리그|강속구|무실점|마운드|불펜|"
    r"バレー|Vリーグ|春高|\bboxen\b"
    r"|\bOT\b|\bvs\.? |\bscores? \d+\b"
    r"|\b(beats?|downs?|defeats?|tops|routs?|edges?|rallies|past|over|lead|leads)\b.*\b\d{1,3}-\d{1,3}\b"
    r"|\b\d{1,3}-\d{1,3}\b.*\b(win|victory|loss|game)\b", re.I)

TEAMS = set("""hawks celtics nets hornets bulls cavaliers cavs mavericks mavs nuggets pistons warriors rockets
pacers clippers lakers grizzlies heat bucks timberwolves wolves pelicans knicks thunder magic 76ers sixers suns blazers
kings spurs raptors jazz wizards cardinals falcons ravens bills panthers bears bengals browns cowboys broncos lions
packers texans colts jaguars chiefs raiders chargers rams dolphins vikings patriots saints giants jets eagles steelers
49ers niners seahawks buccaneers bucs titans commanders diamondbacks braves orioles cubs reds guardians rockies tigers
astros royals angels dodgers marlins brewers twins mets yankees athletics phillies pirates padres mariners rays rangers
nationals bruins sabres canadiens senators hurricanes blackhawks avalanche oilers flames kraken predators islanders
flyers penguins sharks blues lightning canucks capitals
crimson tide buckeyes wolverines bulldogs longhorns sooners gators seminoles volunteers vols trojans hoosiers
boilermakers aggies razorbacks wildcats badgers nittany spartans hawkeyes cornhuskers jayhawks heels devils cougars
utes buffaloes""".split())
GAME_RE = re.compile(r"\b(win|wins|won|straight|streak|beat|beats|top|tops|loss|losses|game|season|coach|trade|"
                     r"trades|signs|comeback|come back|rally|playoff|roster|injury|injured|gm|offense|qb)\b", re.I)


# 유럽 축구 클럽 (대소문자 구분: "nuclear arsenal" 같은 일반 단어는 제외)
CLUB_RE = re.compile(
    r"\b(Arsenal|Man City|Man Utd|Manchester United|Manchester City|Chelsea FC|Tottenham|Newcastle United|"
    r"Aston Villa|Real Madrid|Atlético|Atletico Madrid|FC Barcelona|Barça|Bayern|Borussia|Juventus|Inter Milan|"
    r"AC Milan|PSG|Paris Saint-Germain|Ajax|Benfica|Liverpool FC|Everton|West Ham|Napoli|Galatasaray|Fenerbahçe)\b")


def is_sports(t):
    if SPORTS_RE.search(t) or CLUB_RE.search(t):
        return True
    raw = re.findall(r"[A-Za-z0-9]+", t)
    n = len({w.lower() for w in raw} & TEAMS)
    return n >= 2 or (n >= 1 and bool(GAME_RE.search(t)) and any(w[0].isupper() and w.lower() in TEAMS for w in raw))


# 연예·문화계 소식 (영화·음악·드라마·연예인·시상식·공연·전시 등) → 빼기
CULTURE_RE = re.compile(
    r"\b(celebrit\w*|hollywood|box office|oscars?|academy awards?|grammys?|emmys?|golden globes?|tony awards?|"
    r"bafta|red carpet|music video|album|concert(?! with)|world tour|k-?pop|bts|blackpink|taylor swift|beyonc[eé]|"
    r"kardashians?|actress|movie|films?|film festival|cannes|sundance|sitcom|reality[- ](tv|show|star)|tv series|"
    r"netflix series|broadway|musical|met gala|fashion week|rapper|singer|songwriter|pop star|rock star|"
    r"supermodel|eurovision|tiktok star|influencer|royal baby|horoscope|recipe|gallery|art exhibition|"
    r"kino|schauspieler\w*|cinéma|acteur|actrice|película|actriz|cantante|chanteu\w+|cast members?|cast of)\b"
    r"|(?<!state )(?<!bad )(?<!threat )(?<!non-state )\bactors?\b"
    r"|연예|배우(?![자다고는며기면])|가수(?!요)|아이돌|걸그룹|보이그룹|드라마|영화(?!진흥)|예능|시청률|박스오피스|관객|개봉|컴백|앨범|뮤직비디오|"
    r"콘서트|팬미팅|열애|결혼 발표|뮤지컬|전시회|공연|K팝|케이팝|방탄소년단|블랙핑크|뉴진스|오디션|화보|레드카펫|"
    r"시상식|영화제|넷플릭스 시리즈|웹툰|트로트|패션위크|보컬|흥행|팝스타|축제|피규어|신곡|새 유닛|엑소(?!좀)"
    r"|芸能|俳優|女優|歌手|アイドル|ドラマ|映画|主演|アルバム|コンサート|紅白|声優|アニメ|お笑い|タレント|熱愛|結婚を発表"
    r"|オリコン|芸人|退所を報告|事務所を退所"
    r"|娱乐|演员|电影|票房|综艺|演唱会|艺人|偶像|电视剧|影视|导演", re.I)


def is_culture(t):
    return bool(CULTURE_RE.search(t))


# 기사 주소의 분야 경로로 스포츠·연예 판별 (매체 자체 RSS만 해당, 구글 뉴스 주소는 분야가 안 보임)
SECTION_RE = re.compile(r"^https?://[^/]+/(?:[^?#]*/)?(sports?|entertainment|entertainment-news|celebrity|arts)/", re.I)


NOT_ARTICLE_RE = re.compile(
    r"\[\s*(포토|사진|영상|부고|부음|인사|오늘의 운세|날씨|그래픽|카드뉴스|화보)\s*\]|오늘의 운세|^\s*\[?부고\]?|"
    r"^\s*\d*\s*[A-Za-z가-힣]{1,6}\s*뉴스\s*$|^\s*\[예고\]|MK시그널|골든크로스 돌파종목|"
    r"プレスリリース|PR TIMES|[@＠]Press|職員の募集|採用情報|"
    r"^my fan picks|^(the )?week in (photos|pictures)$|^photos? of the (day|week)$|"
    r"^(in )?photos:?$|^(today'?s|daily) (briefing|digest)$|"
    r"招标|采购|中标|公开招聘|竞价|成交公告|入札|puzzles?\b|crossword|sudoku|wordle|\bquiz\b"
    r"|breaking news\s*[&|]|latest news today|\|\s*(latest|top) (news|stories)$|news: breaking news|^-\s|breaking news and latest headlines|latest headlines, u\.?s\.? news"
    r"|^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2},? \d{4}$|^sitemap\b|show schedule"
    r"|episode schedule|\b\d{1,2}/\d{1,2}/\d{2,4}$|\bobituary\b|^ask \w+ anything|^discuss together"
    r"|^(today'?s )?(podcast|newsletter|crossword|horoscope)|^[\w'’ ]{0,30} with [A-Z][\w'’-]+ [A-Z][\w'’-]+$", re.I)

MAJOR = set("""associated press|ap news|reuters|the new york times|new york times|the washington post|washington post|
the wall street journal|wall street journal|wsj|usa today|los angeles times|cnn|fox news|abc news|cbs news|nbc news|
ms now|msnbc|cnbc|npr|pbs|pbs newshour|bloomberg|bloomberg.com|politico|the hill|axios|new york post|time|newsweek|
the atlantic|business insider|fortune|forbes|the guardian|bbc|bbc.com|bbc news|al jazeera|al jazeera english|
yahoo news|yahoo finance|marketwatch|barron's|the daily beast|huffpost|vox|semafor|washington examiner|
the washington times|washington times|newsmax|breitbart|daily caller|mediaite|the verge|techcrunch|variety|deadline|
tmz|people|chicago tribune|boston globe|the boston globe|san francisco chronicle|miami herald|seattle times|
the seattle times|houston chronicle|dallas morning news|fox business|roll call|propublica|the independent|independent|
financial times|the economist|scotusblog|nhk|nhkニュース|nhk world|朝日新聞|朝日新聞デジタル|読売新聞|読売新聞オンライン|
毎日新聞|日本経済新聞|日経|産経新聞|産経ニュース|東京新聞|共同通信|時事通信|時事ドットコム|tbs news dig|日テレnews|
テレ朝news|fnnプライムオンライン|yahoo!ニュース|nikkei asia|the japan times|japan times|kyodo news|kyodo news+|
the asahi shimbun|the mainichi|sky news|dw|dw.com|france 24|euronews|euronews.com|le monde|le monde.fr|le figaro|
der spiegel|spiegel|die zeit|faz|el país|el pais|ansa|corriere della sera|the telegraph|telegraph|the times|
politico europe|politico.eu|afp|afp.com|tass|kyiv independent|the kyiv independent|xinhua|xinhuanet|cgtn|
global times|china daily|china daily global edition|people's daily online|south china morning post|scmp|caixin|
新华网|人民网|央视网|环球网|凤凰网|澎湃新闻|times of israel|the times of israel|jerusalem post|the jerusalem post|
haaretz|arab news|al arabiya|al arabiya english|the national|gulf news|khaleej times|middle east eye|al-monitor|
anadolu agency|anadolu ajansı|daily sabah|tehran times|iran international|trt world|asharq al-awsat|
asharq al-awsat english|ynetnews|i24news|the new arab|jns.org|
연합뉴스|연합뉴스tv|yonhap news agency|yonhap|kbs|kbs 뉴스|mbc|mbc 뉴스|sbs|sbs 뉴스|jtbc|jtbc news|jtbc 뉴스|ytn|채널a|
mbn|조선일보|중앙일보|동아일보|한겨레|경향신문|한국일보|뉴시스|뉴스1|한국경제|한경닷컴|매일경제|매일경제 신문|서울경제|
머니투데이|국민일보|세계일보|서울신문|문화일보|노컷뉴스|오마이뉴스|프레시안|이데일리|아시아경제|헤럴드경제|파이낸셜뉴스|
조선비즈|전자신문|zdnet korea|지디넷코리아|디지털데일리|the korea herald|korea herald|korea joongang daily|
the korea times|korea times|wired|ars technica|venturebeat|the information|engadget|zdnet|mit technology review|
siliconangle|tom's hardware|cnet|9to5mac|9to5google|the register|digitimes|datacenterdynamics|
cbc|cbc news|cbc.ca|ctv news|ctvnews|global news|the globe and mail|globe and mail|national post|toronto star|
the canadian press|canadian press|sbs news|9news|7news|the sydney morning herald|sydney morning herald|
the australian|abc (australian broadcasting corporation)|the age|afr|australian financial review|
politico.eu|euractiv|euobserver|reuters.com|the hindu|hindustan times|ndtv|india today|the indian express|
le parisien|libération|les echos|franceinfo|bfmtv|tagesschau|zdfheute|süddeutsche zeitung|handelsblatt|
ansa.it|la repubblica|rainews|nhk news|tass.ru|interfax|ria novosti|kommersant|ведомости|рбк""".replace("\n", "").split("|"))

ALIAS = {"nyt": "New York Times", "associated press": "AP News", "ap": "AP News",
         "wsj": "Wall Street Journal", "ms now (구 msnbc)": "MS NOW", "msnbc": "MS NOW", "pbs newshour": "PBS",
         "la times": "Los Angeles Times", "south china morning post": "SCMP"}


def canon(name):
    n = re.sub(r"^the\s+", "", name.strip(), flags=re.I)
    return ALIAS.get(n.lower(), n)


# ───────────────────────── 수집·해석 ─────────────────────────
def fetch(url, data=None, timeout=20):
    headers = {"User-Agent": UA, "Accept": ACCEPT}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded;charset=UTF-8"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout) as r:
        return r.read()


def local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def child(el, *names):
    for c in el:
        if local(c.tag) in names:
            return c
    return None


def text(el, *names):
    c = child(el, *names)
    return (c.text or "").strip() if c is not None and c.text else ""


def strip_html(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    d = None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def norm(s):
    """매체 이름 비교용: 악센트·기호·도메인 꼬리 제거 ("Clarin.com" ↔ "Clarín")"""
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"\.(com|co|net|org|gov|gob|go|ac|or)?(\.[a-z]{2})?$|^the ", "", s.strip())
    return re.sub(r"[^\w]+", "", s)


MAJOR_NORM = {norm(m) for m in MAJOR}
TRUSTED = {}   # 나라 → 그 나라에 등록된 매체 이름·도메인 (main 에서 채움)


def trusted(source, feed):
    n = norm(source)
    if source.lower() in MAJOR or n in MAJOR_NORM:
        return True
    return len(n) >= 3 and any(len(k) >= 3 and (k in n or n in k) for k in TRUSTED.get(feed["c"], ()))


def parse_feed(data, feed):
    root = ET.fromstring(data)
    is_g = "news.google.com" in feed["url"]
    out = []
    for it in (e for e in root.iter() if local(e.tag) in ("item", "entry")):
        title = strip_html(text(it, "title"))
        desc = strip_html(text(it, "description", "summary", "content"))
        link = text(it, "link")
        if not link:
            l = child(it, "link")
            link = l.get("href", "") if l is not None else ""
        ts = None
        for n in ("pubdate", "published", "updated", "date", "issued"):
            ts = parse_date(text(it, n))
            if ts:
                break
        source = feed["name"]
        if is_g:
            pub = text(it, "source")
            k = title.rfind(" - ")
            if k > 0 and len(title) - k - 3 <= 40:
                pub = pub or title[k + 3:].strip()
                title = title[:k].strip()
            if pub:
                source = pub
            # 키워드 검색(site: 없음)은 아무 사이트나 섞이므로 주요 매체·그 나라 등록 매체만
            if (feed.get("major_only") or "site:" not in feed.get("gn", "site:")) and not trusted(source, feed):
                continue
        else:
            # "NBC News 정치" → "NBC News", "Die Zeit (독일)" → "Die Zeit"
            source = re.sub(r"\s+[가-힣·]+$", "", re.sub(r"\s*\([가-힣·\s]+\)$", "", feed["name"])) or feed["name"]
        source = canon(source)
        if not title:
            title = re.sub(r"https?://\S+", "", desc).strip()[:160]
        title = re.sub(r"\s*https?://\S+", "", title).strip()
        # 财联社 등: "05:49:26 【…】" 처럼 시각과 괄호로 감싼 제목 정리
        title = re.sub(r"^\d{1,2}:\d{2}(:\d{2})?\s*", "", title)
        m = re.fullmatch(r"[\[【](.+)[\]】]", title)
        if m and not re.search(r"[\[\]【】]", m.group(1)):
            title = m.group(1).strip()
        if (len(title) < 8 or not ts or NOT_ARTICLE_RE.search(title) or is_sports(title) or is_culture(title)
                or SECTION_RE.search(link)):
            continue
        # "United Kingdom", "تكنولوجيا" 같은 분류 이름(두 단어 이하)은 기사가 아님 (한·중·일 제목은 띄어쓰기가 적어 제외)
        if not CJK.search(title) and len(title.split()) < 3:
            continue
        out.append({"title": title, "link": link, "time": ts, "source": source, "cat": feed["cat"],
                    "c": feed["c"], "breaking": bool(BREAKING_RE.search(title))})
    return out


def fetch_feed(feed):
    for attempt in range(2):
        try:
            return parse_feed(fetch(feed["url"]), feed)
        except Exception:  # noqa: BLE001 - 매체 하나 실패해도 계속
            if attempt:
                return None
            time.sleep(1.5)
    return None


# ───────────────────────── 같은 사건 묶기 ─────────────────────────
STOP = set("""a an the and or but if of to in on at by for from with without into onto over under about after
before as is are was were be been being has have had do does did will would can could should may might must not no yes
it its this that these those he she they we you i his her their our your them him us what which who whom whose when
where why how than then there here also just more most some any all each new says said say report reports according
amid via per up out off down latest update updates live video watch photos news breaking exclusive developing just
inside""".split())
COMMON_ENT = set("""trump biden us usa america american president white house new york state states united news
fox cnn the gop democrat republican senate congress court police city county north south china chinese japan japanese
europe european israel iran prime minister government""".split())
CJK_RUN = re.compile(r"[぀-ヿ㐀-鿿豈-﫿가-힯]+")
CJK = re.compile(r"[぀-ヿ㐀-鿿豈-﫿가-힯]")


def stem(w):
    for suf in ("ments", "ment", "ings", "ing", "ies", "ed", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            w = w[: -len(suf)] + ("y" if suf == "ies" else "")
            break
    return w[:-1] if len(w) > 4 and w.endswith("e") else w


def tokens(title):
    t = re.sub(r"'s\b", "", title.replace("’", "'"))
    all_, ents = set(), set()
    for run in CJK_RUN.findall(t):                      # 일본어·중국어: 두 글자씩
        all_.update(run[i:i + 2] for i in range(len(run) - 1))
    for w in re.findall(r"\w+", t):                     # 아랍어·히브리어 등
        if not CJK.search(w) and re.search(r"[^\x00-\x7f]", w) and len(w) >= 3:
            all_.add(w.lower())
    words = re.findall(r"[A-Za-z0-9]+", t)
    for i, raw in enumerate(words):
        w = raw.lower()
        if w in STOP or (len(w) < 3 and not w.isdigit()):
            continue
        s = stem(w)
        all_.add(s)
        upper = raw == raw.upper()
        if w not in COMMON_ENT and ((raw[0].isupper() and not upper and i > 0) or
                                    (upper and len(raw) >= 3 and re.search(r"[A-Z]", raw))):
            ents.add(s)
    return all_, ents


def similar(a, b):
    (ta, ea), (tb, eb) = a, b
    if not ta or not tb:
        return False
    shared = len(ta & tb)
    if shared < 3:
        return False
    jacc = shared / len(ta | tb)
    over = shared / min(len(ta), len(tb))
    if jacc >= 0.45 or (over >= 0.75 and shared >= 4) or (jacc >= 0.35 and shared >= 8):
        return True
    if len(ea & eb) >= 2 and jacc >= 0.2:
        return True
    # 한·중·일 제목: 두 글자 단위라 조사·어미까지 쪼개져 겹치는 비율이 낮게 나오므로 기준을 낮춤
    # (예: "세종 흉기 피습 중학교 직원 숨져" ↔ "세종 중학교 '흉기 피습' 40대 여성 교직원 끝내 사망")
    if shared >= 5 and over >= 0.45:
        return (sum(1 for t in ta if CJK.search(t)) >= len(ta) * 0.6 and
                sum(1 for t in tb if CJK.search(t)) >= len(tb) * 0.6)
    return False


def cluster(items):
    items = sorted(items, key=lambda x: x["time"])
    clusters, index, seen = [], {}, {}
    for it in items:
        if it["link"] and it["link"] in seen:
            clusters[seen[it["link"]]]["items"].append(it)
            continue
        it["tk"] = tokens(it["title"])
        cands = set()
        for t in it["tk"][0]:
            cands.update(index.get(t, ()))
        best = None
        for ci in sorted(cands, reverse=True):
            c = clusters[ci]
            if it["time"] - c["last"] > 36 * 3600:
                continue
            if any(similar(it["tk"], m["tk"]) for m in c["items"] if "tk" in m):
                best = ci
                break
        if best is None:
            best = len(clusters)
            clusters.append({"items": [], "first": it["time"], "last": it["time"]})
        c = clusters[best]
        c["items"].append(it)
        c["first"], c["last"] = min(c["first"], it["time"]), max(c["last"], it["time"])
        for t in it["tk"][0]:
            index.setdefault(t, set()).add(best)
        if it["link"]:
            seen[it["link"]] = best
    out = []
    for c in sorted(clusters, key=lambda c: c["first"], reverse=True):
        members, keys, sources = sorted(c["items"], key=lambda x: x["time"]), set(), []
        for m in members:
            k = (m["source"], m["title"])
            if k not in keys:
                keys.add(k)
                sources.append(m)
        out.append({"first": c["first"], "sources": sources, "breaking": any(m["breaking"] for m in members),
                    "cats": sorted({m["cat"] for m in members}), "count": len({s["source"] for s in sources}),
                    "countries": list(dict.fromkeys(m.get("c") for m in members))})
    return out


# ───────────────────────── 번역 ─────────────────────────
def is_ko(t):
    n = len(re.findall(r"[가-힣]", t))
    return n > 0 and n > len(t) * 0.3


LANG_WORDS = {   # 점수가 같으면 앞쪽 언어로 (영어는 맨 뒤: "in" 처럼 겹치는 단어 때문에 네덜란드어가 영어로 잡히지 않게)
    "tr": "ve bir için ile bu olarak sonra yeni olan açıkladı karar".split(),
    "id": "yang dan ke dari untuk dengan ini itu akan pada tidak dalam jadi soal".split(),
    "pt": "os da do das dos em na um uma com não ao pelo pela após diz".split(),
    "de": "der die das und nicht mit für auf ist ein eine zu im den von bei nach wird über".split(),
    "fr": "le la les des et une un du pour dans est sur au aux avec pas qui par".split(),
    "es": "el la los las del y en un una para con que por se al más tras".split(),
    "it": "il lo gli della di e che per un una con non sono nel alla dal".split(),
    "nl": "de het een en van niet voor met op zijn naar bij om ook door tijdens wordt worden heeft na uit"
          " over nog meer dan".split(),
    "en": "the and of to in for on with is at from after over says by as".split(),
}


def guess_lang(t):
    """제목 언어 추정 → 번역 요청에 원문 언어를 지정 (자동 감지는 묶음 전체를 한 언어로 봐서 섞이면 일부가 번역 안 됨)"""
    if re.search(r"[぀-ヿ]", t):
        return "ja"
    if re.search(r"[一-鿿]", t):
        return "zh-CN"
    if re.search(r"[؀-ۿ]", t):
        return "ar"
    if re.search(r"[֐-׿]", t):
        return "iw"
    if re.search(r"[Ѐ-ӿ]", t):
        return "ru"
    words = re.findall(r"[a-zà-ÿäöüßğış']+", t.lower())
    if re.search(r"[ğışİ]", t):
        return "tr"
    if re.search(r"[ãõ]", t.lower()):
        return "pt"
    if re.search(r"[äöüß]", t.lower()):
        return "de"
    score = {k: sum(w in v for w in words) for k, v in LANG_WORDS.items()}
    best = max(score, key=score.get)
    return best if score[best] > 0 else "auto"


FUNCTION_WORDS = set("""la le les en de des du un une et il di dei del della dal da per con el los las y
der die das und mit von im the of and to in for on with a is""".split())


def good_ko(src, ko):
    """번역 결과 검사: 원문 그대로이거나, 한글보다 일본어·한자·아랍 문자 등이 많이 남았으면 실패로 본다."""
    if not ko or ko == src:
        return False
    # 번역이 중간에 잘린 경우 (예: 일본어 긴 제목 → 「와우!)
    # (영어 등 라틴 문자는 한국어로 바꾸면 원래 많이 짧아지므로 기준을 낮게)
    if len(src) >= 20 and len(ko) < len(src) * (0.3 if CJK.search(src) else 0.18):
        return False
    hangul = len(re.findall(r"[가-힣]", ko))
    foreign = len(re.findall(r"[぀-ヿ一-鿿؀-ۿ֐-׿Ѐ-ӿ]", ko))
    latin_words = len(re.findall(r"[A-Za-z]{4,}", ko))
    if foreign > hangul * 0.25:
        return False
    # 라틴 문자 원문(영·불·독·이·스)이 덜 번역되어 소문자 일반 단어가 그대로 남은 경우
    # (대문자로 시작하는 고유명사·약어는 그대로 남아도 정상)
    # 단어 경계는 라틴 문자 기준 (한글 조사가 붙은 "kanaal의" 도 원문 단어로 잡히게)
    word = r"(?<![A-Za-zà-ÿ'])[a-zà-ÿ][a-zà-ÿ']+(?![A-Za-zà-ÿ'])"
    src_low = set(re.findall(word, src))
    copied = [w for w in re.findall(word, ko) if w in src_low]
    if len(copied) >= 2:
        return False
    return hangul >= 2 or latin_words <= 1


class Translator:
    def __init__(self):
        try:
            with open(CACHE, encoding="utf-8") as f:
                self.cache = json.load(f)
        except (OSError, ValueError):
            self.cache = {}
        # 예전 실행에서 번역이 덜 된 채 저장된 항목은 버리고 다시 번역
        self.cache = {k: v for k, v in self.cache.items() if good_ko(k, v)}
        self.retry = []
        self.blocked = False
        self.new = 0
        self.errors = {}      # 실패 원인별 횟수 (실행 기록에 출력)
        self.samples = []

    def _err(self, kind, detail):
        self.errors[kind] = self.errors.get(kind, 0) + 1
        if len(self.samples) < 5:
            self.samples.append(f"{kind}: {detail[:160]}")

    def _request(self, lines, sl="auto"):
        data = urllib.parse.urlencode({"q": "\n".join(lines)}).encode()
        res = json.loads(fetch(TR_URL + sl, data=data, timeout=30))
        return "".join(seg[0] for seg in res[0] if seg and seg[0])

    def _chunk(self, lines, sl):
        out = [s.strip() for s in self._request(lines, sl).split("\n")]
        if len(out) != len(lines):
            raise ValueError(f"줄 수 불일치 {len(lines)}→{len(out)}")
        return out

    def _run(self, job, retry=True):
        sl, chunk = job
        if self.blocked:
            return
        try:
            if len(chunk) == 1:   # 한 줄은 줄 나눔 검사 없이 통째로
                res = [self._request(chunk, sl).replace("\n", " ").strip()]
            else:
                res = self._chunk(chunk, sl)
            for s, k in zip(chunk, res):
                if good_ko(s, k):
                    self.cache[s] = k
                    self.new += 1
                elif len(chunk) > 1 or sl != "auto":
                    self.retry.append(s)     # 덜 번역되면 한 줄씩(자동 감지) 다시
        except urllib.error.HTTPError as e:
            if e.code == 429:
                self.blocked = True   # 이번 실행은 번역 중단, 다음 실행 때 이어서
                self._err("429", "요청 과다")
                return
            self._err(f"HTTP {e.code}", chunk[0])
            self._split(sl, chunk, retry)
        except Exception as e:  # noqa: BLE001
            self._err(type(e).__name__, f"{e} | {chunk[0]}")
            self._split(sl, chunk, retry)

    def _split(self, sl, chunk, retry):
        if len(chunk) > 1:
            h = len(chunk) // 2
            self._run((sl, chunk[:h]), retry)
            self._run((sl, chunk[h:]), retry)
        elif retry:               # 한 줄짜리 실패는 잠깐 쉬고 한 번 더
            time.sleep(1.5)
            self._run((sl, chunk), False)

    def translate(self, titles):
        todo = list(dict.fromkeys(t.replace("\n", " ") for t in titles
                                  if not is_ko(t) and t.replace("\n", " ") not in self.cache))
        groups = {}
        for t in todo:
            groups.setdefault(guess_lang(t), []).append(t)
        jobs = []
        for sl, items in groups.items():   # 같은 언어끼리, 작은 묶음(최대 40줄·1800자)으로
            cur, size = [], 0
            for t in items:
                if cur and (size + len(t) > 1800 or len(cur) >= 40):
                    jobs.append((sl, cur))
                    cur, size = [], 0
                cur.append(t)
                size += len(t) + 1
            if cur:
                jobs.append((sl, cur))
        with cf.ThreadPoolExecutor(3) as ex:
            list(ex.map(self._run, jobs))
        # 언어 추정이 틀려 원문 그대로 돌아온 제목: 한 줄씩 자동 감지로 다시 (최대 400개)
        again, self.retry = list(dict.fromkeys(self.retry))[:400], []
        with cf.ThreadPoolExecutor(3) as ex:
            list(ex.map(lambda t: self._run(("auto", [t])), again))
        # 그래도 실패한 제목 (주로 「」!… 가 많은 일본어 제목이 중간에 잘림): 문장부호를 쉼표로 바꿔 한 번 더
        last = [t for t in again if t not in self.cache][:100]
        with cf.ThreadPoolExecutor(3) as ex:
            list(ex.map(self._fallback, last))

    def _fallback(self, t):
        if self.blocked:
            return
        clean = re.sub(r"\s*[「」『』【】!！?？…]+\s*", ", ", t).strip(", ")
        try:
            k = self._request([clean], guess_lang(t)).replace("\n", " ").strip()
        except urllib.error.HTTPError as e:
            if e.code == 429:
                self.blocked = True
            self._err(f"HTTP {e.code}", t)
            return
        except Exception as e:  # noqa: BLE001
            self._err(type(e).__name__, f"{e} | {t}")
            return
        if good_ko(t, k):
            self.cache[t] = k
            self.new += 1
        else:
            self._err("번역 품질 미달", f"{t[:60]} => {k[:60]}")

    def ko(self, t):
        return t if is_ko(t) else self.cache.get(t.replace("\n", " "), t)

    def save(self, keep_titles):
        # 지금 쓰는 제목 + 최근 번역만 남겨 파일이 무한히 커지지 않게
        keep = {t.replace("\n", " ") for t in keep_titles}
        items = list(self.cache.items())
        slim = {k: v for k, v in items if k in keep}
        for k, v in items[-8000:]:
            slim.setdefault(k, v)
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump(slim, f, ensure_ascii=False)


# ───────────────────────── 속보 50개 고르기 ─────────────────────────
OFFICIAL = {"국회", "국방"}


OFFICIAL_MAX = 10     # 국회·국방 발표만으로 들어오는 소식 최대 개수 (나라마다 1개)
# 정부·의회 사이트의 기사 아닌 페이지 (인터뷰 녹취·연설문·일정·통계·모병 홍보 등)
OFFICIAL_JUNK_RE = re.compile(
    r"\b(interview|transcript|speech|remarks|symposium|doorstop|statistics|schedule|appearing in the|"
    r"what's on|this week in|order paper|hansard|written questions?|estat[íi]sticas?|acessibilidade|agenda)\b"
    r"|招聘|征兵|招生|军校|学院|士官|强军|采访|发言人答记者问$", re.I)


def official_only(s):
    """속보 표시·3개 매체 보도 없이 국회·국방 피드로만 들어온 소식"""
    return not s["breaking"] and s["count"] < 3 and bool(OFFICIAL & set(s["cats"]))


def tier(s, now):
    """0: 속보 표시·3개 이상 매체 보도·최근 12시간 국회/국방 발표 · 1: 2개 매체 · 2: 그 밖의 최신 기사"""
    if s["breaking"] or s["count"] >= 3:
        return 0
    if official_only(s) and now - s["first"] <= 12 * 3600:
        return 0
    if s["count"] >= 2:
        return 1
    return 2


def pick(stories):
    """중요한 순서(tier) → 최신순으로 고르되, 한 나라는 최대 PER_COUNTRY개. 고른 뒤 최신순 정렬."""
    now = time.time()
    chosen, per, official = [], {}, set()
    for s in sorted(stories, key=lambda s: (tier(s, now), -s["first"])):
        c = s["countries"][0]
        if per.get(c, 0) >= PER_COUNTRY:
            continue
        if official_only(s):
            if (len(official) >= OFFICIAL_MAX or c in official
                    or OFFICIAL_JUNK_RE.search(s["sources"][0]["title"])):
                continue
            official.add(c)
        per[c] = per.get(c, 0) + 1
        chosen.append(s)
        if len(chosen) >= SHOW:
            break
    return sorted(chosen, key=lambda s: s["first"], reverse=True)


# ───────────────────────── 실행 ─────────────────────────
def feed_url(f, countries):
    if f.get("url"):
        return f["url"]
    return GN.format(q=urllib.parse.quote_plus(f["gn"]), lang=countries[f["c"]]["gn"])


def main():
    t0 = time.time()
    conf = json.load(open(FEEDS, encoding="utf-8"))
    countries, feeds = conf["countries"], conf["feeds"]
    skip = {"www", "news", "com", "co", "net", "org", "gov", "gob", "go", "or", "ac", "uol", "leg"}
    for f in feeds:
        f["url"] = feed_url(f, countries)
        keys = TRUSTED.setdefault(f["c"], set())
        keys.add(norm(re.sub(r"\s*\(.*?\)|\s+[가-힣·]+$", "", f["name"])))
        for dom in re.findall(r"site:([\w.-]+)", f.get("gn", "")):
            labels = [x for x in dom.split(".") if x not in skip and len(x) > 2]
            if labels:
                keys.add(norm(max(labels, key=len)))
    with cf.ThreadPoolExecutor(24) as ex:
        results = list(ex.map(fetch_feed, feeds))
    now = time.time()
    items, ok, failed = [], 0, []
    per_country = {c: [0, 0] for c in countries}      # [성공 피드, 전체 피드]
    for f, res in zip(feeds, results):
        per_country[f["c"]][1] += 1
        if res is None:
            failed.append(f"{f['c']}:{f['name']}")
            continue
        ok += 1
        per_country[f["c"]][0] += 1
        items += [i for i in res if now - HOURS * 3600 <= i["time"] <= now + 600]

    stories = pick(cluster(items))
    # 번역은 화면에 보일 50개 헤드라인만
    used = [s["sources"][0]["title"] for s in stories]
    tr = Translator()
    tr.translate(used)

    def story_json(s):
        lead = s["sources"][0]
        return {"time": int(s["first"]), "b": s["breaking"], "n": s["count"], "cats": s["cats"],
                "c": s["countries"], "k": tr.ko(lead["title"]), "t": lead["title"], "s": lead["source"],
                "l": lead["link"]}

    os.makedirs(OUT, exist_ok=True)
    out = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": ok, "total": len(feeds),
           "translation_paused": tr.blocked,
           "countries": {c: {"name": v["name"], "flag": v["flag"]} for c, v in countries.items()},
           "stories": [story_json(s) for s in stories]}
    with open(os.path.join(OUT, "g20.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    tr.save(used)

    tiers = [tier(s, now) for s in stories]
    print(f"피드 {ok}/{len(feeds)} · 기사 {len(items)} · 속보 {len(stories)}개 "
          f"(속보·3매체+·국회국방 {tiers.count(0)} [국회국방 {sum(map(official_only, stories))}], "
          f"2매체 {tiers.count(1)}, 기타 {tiers.count(2)})")
    print("나라별 피드:", " ".join(f"{c} {a}/{b}" for c, (a, b) in per_country.items()))
    if failed:
        print("실패 피드:", ", ".join(failed))
    missing = sum(1 for t in used if not is_ko(t) and not good_ko(t, tr.ko(t)))
    print(f"새 번역 {tr.new}건 · 미번역 {missing}/{len(used)}{' (번역 제한으로 일부 보류)' if tr.blocked else ''}"
          f" · {time.time() - t0:.0f}초")
    if tr.errors:
        print("번역 실패 원인:", json.dumps(tr.errors, ensure_ascii=False))
        for s in tr.samples:
            print("  -", s)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
