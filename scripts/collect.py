#!/usr/bin/env python3
"""
TopicPane — збір ідей ключових слів і визначення інтенту.

Джерела ідей: Google Autocomplete + Bing Autocomplete
(зерно, зерно + буква алфавіту, питальне слово + зерно).
Інтент: правила-маркери для uk / ru / pl / cs / en,
спірні ключі — Gemini (якщо є секрет GEMINI_API_KEY).

Запуск:  python scripts/collect.py --seed "пластикові вікна" --region ua
Результат: data/reports/<дата>-<регіон>.json + оновлений data/index.json
Тільки стандартна бібліотека Python, без pip install.
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
REPORTS_DIR = DATA_DIR / "reports"
INDEX_FILE = DATA_DIR / "index.json"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
PAUSE = 0.35  # пауза між запитами, щоб не отримати блок

UK_ALPHABET = "абвгґдеєжзиіїйклмнопрстуфхцчшщюя"
RU_ALPHABET = "абвгдежзийклмнопрстуфхцчшщэюя"
EN_ALPHABET = "abcdefghijklmnopqrstuvwxyz"

REGIONS = {
    "ua":    {"name": "Україна (укр)",   "hl": "uk", "gl": "UA", "mkt": "uk-UA", "ddg": "ua-uk", "lang": "uk", "alphabet": UK_ALPHABET},
    "ua-ru": {"name": "Україна (рос)",   "hl": "ru", "gl": "UA", "mkt": "ru-UA", "ddg": "ua-uk", "lang": "ru", "alphabet": RU_ALPHABET},
    "pl":    {"name": "Польща",          "hl": "pl", "gl": "PL", "mkt": "pl-PL", "ddg": "pl-pl", "lang": "pl", "alphabet": "abcdefghijklłmnoprstuwyzśżź"},
    "cz":    {"name": "Чехія",           "hl": "cs", "gl": "CZ", "mkt": "cs-CZ", "ddg": "cz-cs", "lang": "cs", "alphabet": "abcčdefghijklmnoprřsštuvzž"},
    "kz":    {"name": "Казахстан (рос)", "hl": "ru", "gl": "KZ", "mkt": "ru-KZ", "ddg": "kz-ru", "lang": "ru", "alphabet": RU_ALPHABET},
    "ca":    {"name": "Канада (англ)",   "hl": "en", "gl": "CA", "mkt": "en-CA", "ddg": "ca-en", "lang": "en", "alphabet": EN_ALPHABET},
    "us":    {"name": "США",             "hl": "en", "gl": "US", "mkt": "en-US", "ddg": "us-en", "lang": "en", "alphabet": EN_ALPHABET},
}

QUESTION_WORDS = {
    "uk": ["як", "що", "де", "скільки", "чому", "який", "яка", "коли", "чи", "навіщо"],
    "ru": ["как", "что", "где", "сколько", "почему", "какой", "какая", "когда", "зачем"],
    "pl": ["jak", "co", "gdzie", "ile", "dlaczego", "jaki", "jaka", "kiedy", "czy"],
    "cs": ["jak", "co", "kde", "kolik", "proč", "jaký", "jaká", "kdy"],
    "en": ["how", "what", "where", "how much", "why", "which", "when", "best", "is"],
}

# Комерційні модифікатори: "зерно + купити", "купити + зерно" тощо
COMMERCIAL_MODIFIERS = {
    "uk": ["купити", "ціна", "ціни", "вартість", "недорого", "замовити", "доставка", "відгуки", "кращі",
           "рейтинг", "де купити", "оптом", "бу", "знижки", "з установкою", "під ключ"],
    "ru": ["купить", "цена", "цены", "стоимость", "недорого", "заказать", "доставка", "отзывы", "лучшие",
           "рейтинг", "где купить", "оптом", "бу", "скидки", "с установкой", "под ключ"],
    "pl": ["kup", "kupić", "cena", "ceny", "cennik", "tanio", "sklep", "opinie", "najlepsze", "ranking",
           "gdzie kupić", "hurt", "promocja", "z montażem", "producent"],
    "cs": ["koupit", "cena", "ceny", "ceník", "levně", "e-shop", "recenze", "nejlepší", "srovnání",
           "kde koupit", "velkoobchod", "akce", "s montáží", "výrobce"],
    "en": ["buy", "price", "prices", "cost", "cheap", "for sale", "near me", "reviews", "best", "company",
           "installation", "replacement", "where to buy", "wholesale", "deals"],
}
# Модифікатори, які ставимо перед зерном
PREFIX_MODIFIERS = {
    "uk": ["купити", "замовити", "ціна на", "кращі"],
    "ru": ["купить", "заказать", "цена на", "лучшие"],
    "pl": ["kup", "najlepsze", "tanie"],
    "cs": ["koupit", "nejlepší", "levné"],
    "en": ["buy", "best", "cheap"],
}

# ---------------------------------------------------------------------------
# Маркери інтенту.
# Слово до 3 символів — точний збіг токена; довше — збіг за початком (основа);
# фраза з пробілом — пошук підрядка.
# ---------------------------------------------------------------------------
MARKERS = {
    "navigational": {
        "uk": ["офіційн", "сайт", "вхід", "увійти", "кабінет", "особистий кабінет", "гаряча лінія", "контакти", "login"],
        "ru": ["официальн", "сайт", "вход", "войти", "кабинет", "личный кабинет", "горячая линия", "контакты", "login"],
        "pl": ["oficjaln", "strona", "logowanie", "zaloguj", "kontakt", "login"],
        "cs": ["oficiáln", "stránk", "přihlášení", "přihlásit", "kontakt", "login"],
        "en": ["official", "website", "login", "log in", "sign in", "contact", "customer service"],
    },
    "transactional": {
        "uk": ["купи", "придба", "замов", "ціна", "ціни", "ціною", "вартіст", "скільки кошту", "прайс", "доставк",
               "недорог", "дешев", "бу", "б/у", "вживан", "знижк", "акці", "розпродаж", "оптом", "кредит", "розстрочк", "магазин",
               "оренд", "прокат", "під ключ", "встановлен", "монтаж", "ремонт", "записатис", "запис до", "послуг"],
        "ru": ["купи", "приобре", "заказ", "цена", "цены", "ценой", "стоимост", "сколько стоит", "прайс", "доставк",
               "недорог", "дешев", "бу", "б/у", "скидк", "акци", "распродаж", "оптом", "кредит", "рассрочк", "магазин",
               "аренд", "прокат", "под ключ", "установк", "монтаж", "ремонт", "записат", "запись к", "услуг"],
        "pl": ["kup", "kupi", "zamów", "zamowi", "cena", "ceny", "cennik", "koszt", "ile kosztuje", "tanio", "tani",
               "promocj", "rabat", "wyprzedaż", "hurt", "raty", "sklep", "wynajem", "wypożyczal", "montaż", "naprawa",
               "usług", "dostaw"],
        "cs": ["koupi", "koupit", "objedna", "cena", "ceny", "ceník", "kolik stojí", "levn", "sleva", "akce",
               "výprodej", "velkoobchod", "splátk", "obchod", "e-shop", "eshop", "pronájem", "půjčovn", "montáž",
               "oprava", "služb", "doprava zdarma"],
        "en": ["buy", "price", "prices", "pricing", "cost", "how much", "cheap", "order", "deal", "deals",
               "discount", "coupon", "sale", "for sale", "wholesale", "financing", "shop", "store", "rent",
               "rental", "hire", "installation", "install", "replacement", "repair", "service", "services", "quote",
               "book", "company", "companies", "contractor", "contractors"],
    },
    "commercial": {
        "uk": ["кращ", "найкращ", "топ", "рейтинг", "відгук", "порівнян", "огляд", "який вибрати", "яку вибрати",
               "як вибрати", "що краще", "або", "vs", "проти", "аналог", "альтернатив", "виробник", "бренд",
               "характеристик", "модел"],
        "ru": ["лучш", "топ", "рейтинг", "отзыв", "сравнен", "обзор", "какой выбрать", "какую выбрать",
               "как выбрать", "что лучше", "или", "vs", "против", "аналог", "альтернатив", "производител", "бренд",
               "характеристик", "модел"],
        "pl": ["najleps", "lepsz", "top", "ranking", "opini", "porównan", "recenzj", "test", "jaki wybrać",
               "jak wybrać", "co lepsze", "vs", "alternatyw", "producent", "marka", "parametr"],
        "cs": ["nejlepš", "lepší", "top", "žebříček", "recenz", "hodnocen", "srovnání", "test", "jaký vybrat",
               "jak vybrat", "co je lepší", "nebo", "vs", "alternativ", "výrobce", "značk", "parametr"],
        "en": ["best", "top", "review", "reviews", "rating", "compare", "comparison", "vs", "versus",
               "alternative", "alternatives", "brand", "brands", "which is better", "how to choose", "specs"],
    },
    "informational": {
        "uk": ["як", "що", "де", "коли", "чому", "навіщо", "скільки", "чи", "який", "яка", "яке", "які", "що таке",
               "своїми руками", "інструкці", "види", "типи", "причин", "правила", "схема", "розмір", "норм",
               "переваги", "недоліки", "плюси", "мінуси", "значення", "приклад", "фото", "відео", "історія"],
        "ru": ["как", "что", "где", "когда", "почему", "зачем", "сколько", "ли", "какой", "какая", "какое",
               "какие", "что такое", "своими руками", "инструкци", "виды", "типы", "причин", "правила", "схема",
               "размер", "норм", "преимуществ", "недостат", "плюсы", "минусы", "значение", "пример", "фото",
               "видео", "история"],
        "pl": ["jak", "co", "gdzie", "kiedy", "dlaczego", "ile", "jaki", "jaka", "jakie", "co to", "co to jest",
               "instrukcj", "rodzaje", "typy", "przyczyn", "zasady", "schemat", "rozmiar", "norm", "zalety", "wady",
               "znaczenie", "przykład", "zdjęci", "historia", "samodzielnie"],
        "cs": ["jak", "co", "kde", "kdy", "proč", "kolik", "jaký", "jaká", "jaké", "co je", "návod", "druhy",
               "typy", "příčin", "pravidla", "schéma", "rozměr", "norm", "výhody", "nevýhody", "význam",
               "příklad", "fotk", "historie", "svépomocí"],
        "en": ["how", "what", "where", "when", "why", "who", "which", "is", "are", "can", "does", "do", "guide",
               "tutorial", "diy", "types", "meaning", "definition", "examples", "ideas", "tips", "pros and cons",
               "difference", "history", "size", "sizes"],
    },
}

UA_CITIES = [
    "київ", "києві", "вінниц", "луцьк", "дніпр", "донецьк", "житомир", "ужгород", "запоріж", "івано-франківськ",
    "кропивницьк", "луганськ", "львів", "миколаїв", "одес", "полтав", "рівн", "суми", "сумах", "тернопіл",
    "харків", "херсон", "хмельницьк", "черкас", "чернівц", "чернігів", "чернігові", "кривий", "ріг", "кривому",
    "розі", "маріупол", "кременчу", "біла", "церкв", "білій", "церкві", "бровар", "бориспіл", "ірпін",
    "ірпені", "буча", "бучі", "вишгород", "гостомел", "обухів", "фастів", "васильків", "боярк", "вишнев",
    "славутич", "бердичів", "коростен", "новоград", "звягел", "мукачев", "берегов", "хуст", "виноградів", "свалява",
    "рахів", "тячів", "перечин", "іршав", "чоп", "кам'янець-подільськ", "шепетівк", "нетішин", "старокостянтинів", "коломи",
    "калуш", "надвірн", "долин", "бурштин", "яремч", "болехів", "трускавц", "дрогобич", "стрий", "червоноград",
    "шептицьк", "самбір", "борислав", "жовкв", "яворів", "золочів", "новояворівськ", "ковел", "володимир", "нововолинськ",
    "ковель", "здолбунів", "дубн", "вараш", "сарн", "костопіл", "кременец", "чортків", "бережан", "збараж",
    "хотин", "сторожинець", "новодністровськ", "могилів-подільськ", "жмеринк", "хмільник", "гайсин", "ладижин", "козятин", "тульчин",
    "бар", "уман", "сміл", "золотонош", "канів", "ватутін", "олександрі", "світловодськ", "знам'янк", "кам'янськ",
    "нікопол", "павлоград", "новомосковськ", "самар", "жовті", "води", "марганец", "покров", "первомайськ", "вознесенськ",
    "южноукраїнськ", "очаків", "ізмаїл", "білгород-дністровськ", "чорноморськ", "південне", "подільськ", "балт", "роздільн", "бердянськ",
    "мелітопол", "енергодар", "токмак", "ковар", "новоолександрівськ", "мирноград", "краматорськ", "слов'янськ", "покровськ", "бахмут",
    "дружківк", "костянтинівк", "ізюм", "куп'янськ", "лозов", "чугуїв", "балаклі", "мерефа", "люботин", "нова",
    "каховка", "каховка", "скадовськ", "генічеськ", "нікопол", "лубни", "миргород", "гадяч", "пирятин", "горішні",
    "плавні", "карлівк", "конотоп", "шостк", "ромн", "охтирк", "лебедин", "тростянець", "ніжин", "прилук",
    "бахмач", "новгород-сіверськ", "корюківк", "городок",
]

LOCAL_MARKERS = {
    "uk": ["біля мене", "поруч", "поблизу", "на карті", "київ", "києві", "львів", "харків", "одес", "дніпр",
           "запоріжж", "вінниц", "ужгород", "мукачев", "івано-франківськ", "тернопіл", "луцьк", "рівн", "полтав",
           ] + UA_CITIES,
    "ru": ["рядом", "возле меня", "поблизости", "на карте", "киев", "львов", "харьков", "одесс", "днепр",
           "запорож", "винниц", "житомир", "николаев", "полтав", "чернигов", "черкасс", "кривой рог", "ужгород",
           "ровн", "луцк", "тернопол", "ивано-франковск", "хмельницк", "черновц", "херсон", "сум", "мариупол",
           "алматы", "алма-ат", "астан", "нур-султан", "шымкент", "караганд", "актоб", "актау", "атырау",
           "павлодар", "усть-каменогорск", "семе", "костана", "кызылорд", "уральск", "петропавловск", "тараз",
           "туркестан", "талдыкорган", "кокшетау", "экибастуз", "темиртау", "жезказган"],
    "pl": ["w pobliżu", "blisko mnie", "na mapie", "warszaw", "krak", "wrocław", "poznań", "gdańsk", "łódź", "lodz",
           "szczecin", "lublin", "katowic", "białyst", "bydgoszcz", "gdyni", "gdynia", "częstochow", "radom",
           "toruń", "toruni", "sosnowc", "kielc", "rzesz", "gliwic", "zabrz", "olsztyn", "bielsk", "bytom",
           "zielon", "rybnik", "ruda śląsk", "opol", "tychy", "gorzów", "elbląg", "płock", "wałbrzych",
           "włocław", "tarn", "chorzów", "koszalin", "kalisz", "legnic", "grudziądz", "słupsk", "jaworzn"],
    "cs": ["v okolí", "poblíž", "na mapě", "praha", "praze", "brno", "brně", "ostrav", "plzeň", "plzni", "liberec",
           "olomouc", "pardubic", "hradec králové", "hradci králové", "české budějovice", "českých budějovicích",
           "ústí nad labem", "ústí", "zlín", "kladn", "most", "opav", "frýdek", "karvin", "jihlav", "teplic",
           "děčín", "chomutov", "karlovy vary", "karlových varech", "jablonec", "mladá boleslav", "prostějov",
           "přerov", "třebíč", "znojm", "kolín", "tábor", "příbram", "cheb", "písek", "trutnov", "kroměříž"],
    "en": ["near me", "nearby", "near", "toronto", "vaughan", "mississauga", "brampton", "ottawa", "hamilton",
           "markham", "richmond hill", "oakville", "vancouver", "montreal", "calgary", "edmonton", "ontario", "gta"],
}

INTENT_ORDER = ["navigational", "transactional", "commercial", "informational"]

# Сильні транзакційні маркери перемагають питальну форму ("як купити", "how much").
STRONG_TRANSACTIONAL = {
    "uk": ["купи", "придба", "замов", "ціна", "ціни", "вартіст", "скільки кошту", "прайс", "де купити"],
    "ru": ["купи", "приобре", "заказ", "цена", "цены", "стоимост", "сколько стоит", "прайс", "где купить"],
    "pl": ["kup", "kupi", "zamów", "zamowi", "cena", "ceny", "cennik", "ile kosztuje", "gdzie kupić"],
    "cs": ["koupi", "koupit", "objedna", "cena", "ceny", "ceník", "kolik stojí", "kde koupit"],
    "en": ["buy", "price", "prices", "pricing", "how much", "order", "for sale", "where to buy", "quote"],
}


def normalize(text: str) -> str:
    text = text.lower().replace("ё", "е").replace("’", "'").replace("`", "'")
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list:
    return re.findall(r"[\w'-]+", text, flags=re.UNICODE)


def marker_hit(norm_text: str, toks: list, marker: str) -> bool:
    if " " in marker:
        return f" {marker}" in f" {norm_text}"
    if len(marker) <= 3:
        return marker in toks
    return any(t.startswith(marker) for t in toks)


def detect_local(keyword: str, lang: str) -> bool:
    norm = normalize(keyword)
    toks = tokens(norm)
    return any(marker_hit(norm, toks, m) for m in LOCAL_MARKERS.get(lang, []))


def detect_intent(keyword: str, lang: str, brands: list) -> tuple:
    """Повертає (intent, marker) або ("mixed", "")."""
    norm = normalize(keyword)
    toks = tokens(norm)
    for brand in brands:
        if brand and brand in norm:
            return "navigational", brand

    def first_hit(intent_markers):
        for marker in intent_markers.get(lang, []):
            if marker_hit(norm, toks, marker):
                return marker
        return ""

    hit = first_hit(MARKERS["navigational"])
    if hit:
        return "navigational", hit
    hit = first_hit(STRONG_TRANSACTIONAL)
    if hit:
        return "transactional", hit
    hit = first_hit(MARKERS["commercial"])
    if hit:
        return "commercial", hit
    # Ключ починається з питального слова — інформаційний ("як встановити вікна")
    starts = [q for q in QUESTION_WORDS.get(lang, []) if norm == q or norm.startswith(q + " ")]
    if starts and starts[0] not in ("best",):
        return "informational", starts[0]
    for intent in INTENT_ORDER:
        for marker in MARKERS[intent].get(lang, []):
            if marker_hit(norm, toks, marker):
                return intent, marker
    # Локальний запит без інших маркерів ("вікна ужгород", "near me") — шукають виконавця
    if detect_local(keyword, lang):
        return "transactional", "local"
    return "mixed", ""


def modifier(keyword: str, seed: str) -> str:
    """Частина ключа без слів зерна — зручно для групування."""
    seed_stems = {t[:5] for t in tokens(normalize(seed))}
    rest = [t for t in tokens(normalize(keyword)) if t[:5] not in seed_stems]
    return " ".join(rest)


# ---------------------------------------------------------------------------
# Автопідказки
# ---------------------------------------------------------------------------
def http_get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
    try:
        return json.loads(raw.decode(charset))
    except (UnicodeDecodeError, LookupError):
        return json.loads(raw.decode("utf-8", errors="replace"))


def google_suggest(query: str, region: dict) -> list:
    params = urllib.parse.urlencode({
        "client": "firefox", "hl": region["hl"], "gl": region["gl"],
        "ie": "UTF-8", "oe": "UTF-8", "q": query,
    })
    data = http_get_json(f"https://suggestqueries.google.com/complete/search?{params}")
    return data[1] if isinstance(data, list) and len(data) > 1 else []


def bing_suggest(query: str, region: dict) -> list:
    params = urllib.parse.urlencode({"query": query, "mkt": region["mkt"]})
    data = http_get_json(f"https://api.bing.com/osjson.aspx?{params}")
    return data[1] if isinstance(data, list) and len(data) > 1 else []


def ddg_suggest(query: str, region: dict) -> list:
    params = urllib.parse.urlencode({"q": query, "kl": region.get("ddg", "wt-wt")})
    data = http_get_json(f"https://duckduckgo.com/ac/?{params}")
    return [x.get("phrase", "") for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def build_queries(seed: str, region: dict) -> list:
    queries = [seed]
    queries += [f"{seed} {ch}" for ch in region["alphabet"]]
    lang = region["lang"]
    queries += [f"{q} {seed}" for q in QUESTION_WORDS.get(lang, [])]
    queries += [f"{seed} {m}" for m in COMMERCIAL_MODIFIERS.get(lang, [])]
    queries += [f"{m} {seed}" for m in PREFIX_MODIFIERS.get(lang, [])]
    seen, unique = set(), []
    for q in queries:
        if q not in seen:
            seen.add(q)
            unique.append(q)
    return unique


def collect(seed: str, region: dict, use_bing: bool = True) -> dict:
    found = {}  # keyword -> set(sources)
    queries = build_queries(seed, region)
    engines = [("google", google_suggest), ("duckduckgo", ddg_suggest)]
    if use_bing:
        engines.append(("bing", bing_suggest))
    errors = {name: 0 for name, _ in engines}
    disabled = set()
    for i, q in enumerate(queries, 1):
        for name, fn in engines:
            if name in disabled:
                continue
            try:
                for s in fn(q, region):
                    key = normalize(s)
                    if key:
                        found.setdefault(key, set()).add(name)
            except Exception as exc:  # мережеві помилки не зупиняють збір
                errors[name] += 1
                if errors[name] <= 3:
                    print(f"  ! {name}: '{q}': {exc}", file=sys.stderr)
                if errors[name] >= 5 and name != "google":
                    disabled.add(name)
                    print(f"  ! {name} вимкнено після {errors[name]} помилок", file=sys.stderr)
            time.sleep(PAUSE)
        if i % 10 == 0:
            print(f"  … {i}/{len(queries)} запитів, знайдено {len(found)}")
    print(f"Помилки: {errors}")
    return found


# ---------------------------------------------------------------------------
# Gemini для ключів без явних маркерів
# ---------------------------------------------------------------------------
def gemini_intents(keywords: list, lang: str) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or not keywords:
        return {}
    model = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    result = {}
    for start in range(0, len(keywords), 60):
        batch = keywords[start:start + 60]
        prompt = (
            "You are an SEO specialist. Classify the search intent of each keyword "
            f"(language: {lang}). Use exactly one of: transactional, commercial, informational, navigational. "
            "Return only a JSON array of objects: [{\"k\": keyword, \"i\": intent}].\n\n"
            + "\n".join(batch)
        )
        body = json.dumps({
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
        }).encode("utf-8")
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json", "x-goog-api-key": api_key,
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            text = payload["candidates"][0]["content"]["parts"][0]["text"]
            for row in json.loads(text):
                k, i = normalize(str(row.get("k", ""))), str(row.get("i", "")).lower().strip()
                if k and i in INTENT_ORDER:
                    result[k] = i
        except Exception as exc:
            print(f"  ! Gemini: {exc}", file=sys.stderr)
        time.sleep(1)
    return result


# ---------------------------------------------------------------------------
def build_report(seed: str, region_code: str, found: dict, brands: list) -> dict:
    region = REGIONS[region_code]
    lang = region["lang"]
    rows = []
    for kw, sources in found.items():
        intent, marker = detect_intent(kw, lang, brands)
        rows.append({
            "keyword": kw,
            "intent": intent,
            "intent_source": "rules" if intent != "mixed" else "",
            "marker": marker,
            "local": detect_local(kw, lang),
            "modifier": modifier(kw, seed),
            "words": len(tokens(kw)),
            "sources": sorted(sources),
            "volume": None,
            "kd": None,
        })

    unknown = [r["keyword"] for r in rows if r["intent"] == "mixed"]
    ai = gemini_intents(unknown, lang)
    for r in rows:
        if r["keyword"] in ai:
            r["intent"], r["intent_source"] = ai[r["keyword"]], "ai"

    rows.sort(key=lambda r: (-len(r["sources"]), r["words"], r["keyword"]))
    counts = {}
    for r in rows:
        counts[r["intent"]] = counts.get(r["intent"], 0) + 1

    return {
        "seed": seed,
        "region": region_code,
        "region_name": region["name"],
        "created": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(rows),
        "intents": counts,
        "keywords": rows,
    }


def save_report(report: dict) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = REPORTS_DIR / f"{stamp}-{report['region']}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    index = []
    if INDEX_FILE.exists():
        try:
            index = json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            index = []
    index.insert(0, {
        "file": f"data/reports/{path.name}",
        "seed": report["seed"],
        "region": report["region"],
        "region_name": report["region_name"],
        "created": report["created"],
        "count": report["count"],
    })
    INDEX_FILE.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description="TopicPane: збір ключів з автопідказок")
    parser.add_argument("--seed", required=True, help="Зерно, напр. 'пластикові вікна'")
    parser.add_argument("--region", default="ua", choices=sorted(REGIONS))
    parser.add_argument("--brands", default="", help="Бренди через кому (навігаційний інтент)")
    parser.add_argument("--no-bing", action="store_true", help="Тільки Google")
    args = parser.parse_args()

    seed = normalize(args.seed)
    if not seed:
        sys.exit("Порожнє зерно")
    brands = [normalize(b) for b in args.brands.split(",") if b.strip()]

    print(f"Зерно: «{seed}», регіон: {REGIONS[args.region]['name']}")
    found = collect(seed, REGIONS[args.region], use_bing=not args.no_bing)
    if not found:
        sys.exit("Підказок не знайдено — перевір зерно або спробуй пізніше")
    report = build_report(seed, args.region, found, brands)
    path = save_report(report)
    print(f"Готово: {report['count']} ключів → {path.relative_to(ROOT)}")
    print("Інтенти:", report["intents"])


if __name__ == "__main__":
    main()
