#!/usr/bin/env python3
"""세계 속보 수집기 (GitHub Actions에서 15분마다 실행).

지역별(한국/미국/일본/유럽/중국/중동) 주요 매체 피드와 AI 기업 소식을 모아
  1) 스포츠·연예·문화·비기사 제외
  2) 같은 사건 묶기
  3) 화면에 보일 제목을 한국어로 번역 (번역은 cache에 저장해 재사용)
한 뒤 docs/data/<지역>.json 으로 저장한다. 폰의 웹앱은 이 파일만 읽는다.

표준 라이브러리만 사용:  python collector/collect.py
"""
import concurrent.futures as cf
import html
import json
import os
import re
import sys
import time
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
NEWEST = 60           # 지역별로 남길 최신 사건 수
IMPORTANT = 40        # 그 외에 남길 중요 사건(속보·3개 매체 이상) 수
UA = "Mozilla/5.0 (Linux; Android 14) WorldNews/1.0"
ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.8"
TR_URL = "https://translate.googleapis.com/translate_a/single?client=gtx&dt=t&tl=ko&sl="

# ───────────────────────── 필터 규칙 ─────────────────────────
BREAKING_RE = re.compile(
    r"^\W*(breaking|just in|live|urgent|alert|developing)\b\s*(news)?\s*[:\-–—|]"
    r"|\bbreaking news\b|\blive updates?\b|\bdeveloping story\b|\bjust in\b(?! time)"
    r"|速報|快讯|突发|快訊|突發|عاجل|eilmeldung|^urgent|alerte info|última hora|ultim'ora|מבזק"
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
    r"chess|schach\w*|échecs|scacchi|ajedrez|grandmaster)\b"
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
                     r"trades|signs|comeback|come back|rally|playoff|roster|injury|injured)\b", re.I)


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
    r"kino|schauspieler\w*|cinéma|acteur|actrice|película|actriz|cantante|chanteu\w+)\b"
    r"|(?<!state )(?<!bad )(?<!threat )(?<!non-state )\bactors?\b"
    r"|연예|배우(?![자다고는며기면])|가수(?!요)|아이돌|걸그룹|보이그룹|드라마|영화(?!진흥)|예능|시청률|박스오피스|관객|개봉|컴백|앨범|뮤직비디오|"
    r"콘서트|팬미팅|열애|결혼 발표|뮤지컬|전시회|공연|K팝|케이팝|방탄소년단|블랙핑크|뉴진스|오디션|화보|레드카펫|"
    r"시상식|영화제|넷플릭스 시리즈|웹툰|트로트|패션위크|보컬|흥행|팝스타|축제|피규어"
    r"|芸能|俳優|女優|歌手|アイドル|ドラマ|映画|主演|アルバム|コンサート|紅白|声優|アニメ|お笑い|タレント|熱愛|結婚を発表"
    r"|娱乐|演员|电影|票房|综艺|演唱会|艺人|偶像|电视剧|影视|导演", re.I)


def is_culture(t):
    return bool(CULTURE_RE.search(t))


# AI 관련 기업·기술 소식 (AI 기업 속보 탭에 들어갈 기사)
AI_UPPER_RE = re.compile(r"(?<![A-Za-z])(AI|A\.I\.|AGI|LLMs?|GPUs?|HBM)(?![A-Za-z])")   # 대문자만
AI_RE = re.compile(
    r"\b(artificial intelligence|generative|chatbots?|openai|chatgpt|gpt-?\d\w*|sora|anthropic|gemini|"
    r"deepmind|nvidia|copilot|xai|grok|mistral|deepseek|qwen|perplexity|hugging ?face|llama ?\d|"
    r"claude (ai|code|opus|sonnet|haiku|\d)|"
    r"superintelligence|data cent(er|re)s?|blackwell|tsmc|altman|jensen huang|amodei|nadella|pichai|stargate|"
    r"coreweave|scale ai|cohere|midjourney|humanoids?|robotaxis?|waymo|machine learning|ai chips?)\b"
    r"|인공지능|생성형|챗GPT|챗지피티|오픈AI|엔비디아|앤트로픽|제미나이|딥시크|하이퍼클로바|데이터센터|휴머노이드"
    r"|人工知能|生成AI|人工智能|大模型|英伟达", re.I)


def is_ai(t):
    return bool(AI_UPPER_RE.search(t) or AI_RE.search(t))


NOT_ARTICLE_RE = re.compile(
    r"\[\s*(포토|사진|영상|부고|부음|인사|오늘의 운세|날씨|그래픽|카드뉴스|화보)\s*\]|오늘의 운세|^\s*\[?부고\]?|"
    r"^\s*\d*\s*[A-Za-z가-힣]{1,6}\s*뉴스\s*$|^my fan picks|^(the )?week in (photos|pictures)$|^photos? of the (day|week)$|"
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
siliconangle|tom's hardware|cnet|9to5mac|9to5google|the register|digitimes|datacenterdynamics""".replace("\n", "").split("|"))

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
            if feed.get("major_only") and source.lower() not in MAJOR:
                continue
        else:
            # "NBC News 정치" → "NBC News", "Die Zeit (독일)" → "Die Zeit"
            source = re.sub(r"\s+[가-힣·]+$", "", re.sub(r"\s*\([가-힣·\s]+\)$", "", feed["name"])) or feed["name"]
        source = canon(source)
        if not title:
            title = re.sub(r"https?://\S+", "", desc).strip()[:160]
        title = re.sub(r"\s*https?://\S+", "", title).strip()
        if len(title) < 8 or not ts or NOT_ARTICLE_RE.search(title) or is_sports(title) or is_culture(title):
            continue
        # "United Kingdom", "تكنولوجيا" 같은 분류 이름(두 단어 이하)은 기사가 아님 (한·중·일 제목은 띄어쓰기가 적어 제외)
        if not CJK.search(title) and len(title.split()) < 3:
            continue
        out.append({"title": title, "link": link, "time": ts, "source": source, "cat": feed["cat"],
                    "breaking": bool(BREAKING_RE.search(title))})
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
    return len(ea & eb) >= 2 and jacc >= 0.2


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
                    "cats": sorted({m["cat"] for m in members}), "count": len({s["source"] for s in sources})})
    return out


# ───────────────────────── 번역 ─────────────────────────
def is_ko(t):
    n = len(re.findall(r"[가-힣]", t))
    return n > 0 and n > len(t) * 0.3


LANG_WORDS = {   # 점수가 같으면 앞쪽 언어로 (영어는 맨 뒤: "in" 처럼 겹치는 단어 때문에 네덜란드어가 영어로 잡히지 않게)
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
    words = re.findall(r"[a-zà-ÿäöüß']+", t.lower())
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


# ───────────────────────── 전 지역 속보 ─────────────────────────
BREAKING_MAX = 60


def merge_breaking(stories_by_region):
    """지역별 속보(속보 표시 또는 3개 매체 이상)를 모아 같은 사건은 지역을 합쳐 하나로."""
    picked = [(r, s) for r, st in stories_by_region.items() if r != "ai"     # AI 탭은 주제별 모음이라 제외
              for s in st if s["breaking"] or s["count"] >= 3]
    picked.sort(key=lambda rs: rs[1]["first"], reverse=True)
    groups = []
    for r, s in picked:
        toks = [tokens(m["title"]) for m in s["sources"]]
        target = None
        for g in groups:
            if abs(g["first"] - s["first"]) <= 36 * 3600 and any(similar(a, b) for a in toks for b in g["toks"]):
                target = g
                break
        if target is None:
            groups.append({"regions": [r], "sources": list(s["sources"]), "first": s["first"], "toks": toks,
                           "breaking": s["breaking"], "cats": list(s["cats"])})
            continue
        if r not in target["regions"]:
            target["regions"].append(r)
        seen = {(m["source"], m["title"]) for m in target["sources"]}
        target["sources"] += [m for m in s["sources"] if (m["source"], m["title"]) not in seen]
        target["first"] = min(target["first"], s["first"])
        target["toks"] += toks
        target["breaking"] = target["breaking"] or s["breaking"]
        target["cats"] = sorted(set(target["cats"]) | set(s["cats"]))
    for g in groups:
        g["sources"].sort(key=lambda m: m["time"])
        g["count"] = len({m["source"] for m in g["sources"]})
        del g["toks"]
    groups.sort(key=lambda g: g["first"], reverse=True)
    return groups[:BREAKING_MAX]


# ───────────────────────── 실행 ─────────────────────────
def main():
    t0 = time.time()
    feeds = json.load(open(FEEDS, encoding="utf-8"))
    jobs = [(r, f) for r, fs in feeds.items() for f in fs]
    with cf.ThreadPoolExecutor(24) as ex:
        results = list(ex.map(lambda rf: fetch_feed(rf[1]), jobs))
    now = time.time()
    by_region = {r: {"items": [], "ok": 0, "total": len(fs)} for r, fs in feeds.items()}
    for (r, _), res in zip(jobs, results):
        if res is not None:
            by_region[r]["ok"] += 1
            by_region[r]["items"] += [i for i in res if now - HOURS * 3600 <= i["time"] <= now + 600]
    # AI 기업 속보: AI 전용 피드 중 AI 관련 제목(기업 공식 발표는 전부) + 다른 지역 기사 중 AI 관련 제목
    if "ai" in by_region:
        ai = by_region["ai"]
        ai["items"] = [i for i in ai["items"] if i["cat"] == "기업 발표" or is_ai(i["title"])]
        ai["items"] += [dict(i) for r, d in by_region.items() if r != "ai" for i in d["items"] if is_ai(i["title"])]

    tr = Translator()
    stories_by_region, used = {}, []
    for r, d in by_region.items():
        # 화면은 최대 30개만 보여주므로: 최신 60개 + 그보다 오래됐어도 중요한 사건(속보·3개 매체 이상) 40개까지
        # (분야·속보 필터를 걸어도 30개를 채울 수 있을 만큼만 남겨 데이터를 가볍게)
        all_st = cluster(d["items"])
        extra = [s for s in all_st[NEWEST:] if s["breaking"] or s["count"] >= 3][:IMPORTANT]
        stories = sorted(all_st[:NEWEST] + extra, key=lambda s: s["first"], reverse=True)
        stories_by_region[r] = stories
        # 번역은 사건마다 대표 헤드라인 하나만 (묶인 다른 매체 제목·기사 본문은 원문 그대로,
        # 기사 사이트에서 브라우저 번역 기능으로 보면 됨)
        used += [s["sources"][0]["title"] for s in stories]

    # 전 지역 속보: 각 지역의 속보·3개 매체 이상 사건을 모아, 여러 지역에 같은 사건이 있으면 하나로
    breaking = merge_breaking(stories_by_region)
    used += [g["sources"][0]["title"] for g in breaking]
    tr.translate(used)

    os.makedirs(OUT, exist_ok=True)
    updated = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def story_json(s, regions=None):
        o = {"time": int(s["first"]), "b": s["breaking"], "n": s["count"], "cats": s["cats"],
             "k": tr.ko(s["sources"][0]["title"]),   # 대표 헤드라인 한국어
             "src": [{"s": m["source"], "t": m["title"], "l": m["link"], "time": int(m["time"])}
                     for m in s["sources"]]}
        if regions:
            o["rg"] = regions
        return o

    for r, stories in stories_by_region.items():
        d = by_region[r]
        out = {"updated": updated, "ok": d["ok"], "total": d["total"], "articles": len(d["items"]),
               "translation_paused": tr.blocked, "stories": [story_json(s) for s in stories]}
        with open(os.path.join(OUT, f"{r}.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    ok = sum(d["ok"] for d in by_region.values())
    total = sum(d["total"] for d in by_region.values())
    out = {"updated": updated, "ok": ok, "total": total, "translation_paused": tr.blocked,
           "stories": [story_json(g, g["regions"]) for g in breaking]}
    with open(os.path.join(OUT, "breaking.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"전 지역 속보 {len(breaking)}건")
    tr.save(used)
    summary = {r: f"{d['ok']}/{d['total']} 매체, 기사 {len(d['items'])}, 사건 {len(stories_by_region[r])}"
               for r, d in by_region.items()}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    shown = used
    missing = sum(1 for t in shown if not is_ko(t) and not good_ko(t, tr.ko(t)))
    print(f"새 번역 {tr.new}건 · 미번역 {missing}/{len(shown)}{' (번역 제한으로 일부 보류)' if tr.blocked else ''}"
          f" · {time.time() - t0:.0f}초")
    if tr.errors:
        print("번역 실패 원인:", json.dumps(tr.errors, ensure_ascii=False))
        for s in tr.samples:
            print("  -", s)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
